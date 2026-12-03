'use strict';
// Minimal Cloud-Optimized GeoTIFF reader over HTTP range requests.
//
// Supports what the ICGC elevation COGs use: BigTIFF or classic TIFF, tiled,
// one float32 band, DEFLATE or no compression, predictor 1, 2 or 3, overviews.
// Tiles are cached in memory (LRU) and, compressed, on disk.

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { ProviderError, httpGetRange, pool } = require('./net');

const TYPE_SIZE = { 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 16: 8, 17: 8, 18: 8 };

function readScalar(buf, pos, typ) {
  switch (typ) {
    case 1: return buf.readUInt8(pos);
    case 3: return buf.readUInt16LE(pos);
    case 4: return buf.readUInt32LE(pos);
    case 8: return buf.readInt16LE(pos);
    case 9: return buf.readInt32LE(pos);
    case 11: return buf.readFloatLE(pos);
    case 12: return buf.readDoubleLE(pos);
    case 16: case 18: return Number(buf.readBigUInt64LE(pos));
    case 17: return Number(buf.readBigInt64LE(pos));
    default: throw new ProviderError(`Tipo TIFF no soportado: ${typ}`);
  }
}

class CogReader {
  // fetchRange(url, start, length) -> Buffer; cacheDir null disables the disk cache.
  constructor(url, { fetchRange = httpGetRange, cacheDir = null, memoryTiles = 96 } = {}) {
    this.url = url;
    this.fetchRange = fetchRange;
    this.memoryTiles = memoryTiles;
    this.tiles = new Map(); // insertion order = LRU order
    this.pending = new Map();
    this.disk = cacheDir ? path.join(cacheDir, crypto.createHash('sha1').update(url).digest('hex').slice(0, 16)) : null;
  }

  static async open(url, opts) {
    const r = new CogReader(url, opts);
    await r.readHeader();
    return r;
  }

  async readHeader() {
    const head = await this.fetchRange(this.url, 0, 65536);
    if (head.toString('latin1', 0, 2) !== 'II') throw new ProviderError('Solo se soportan TIFF little-endian');
    const big = head.readUInt16LE(2) === 43;
    const ptr = (buf, pos) => (big ? Number(buf.readBigUInt64LE(pos)) : buf.readUInt32LE(pos));
    const bytesAt = async (pos, size) => (pos + size <= head.length ? head.subarray(pos, pos + size) : this.fetchRange(this.url, pos, size));

    const readIfd = async (off) => {
      const buf = off + 4096 <= head.length ? head : await this.fetchRange(this.url, off, 4096);
      const o = buf === head ? off : 0;
      const n = big ? Number(buf.readBigUInt64LE(o)) : buf.readUInt16LE(o);
      const [entry, start, inline] = big ? [20, o + 8, 8] : [12, o + 2, 4];
      const tags = new Map();
      for (let i = 0; i < n; i++) {
        const e = start + entry * i;
        const count = big ? Number(buf.readBigUInt64LE(e + 4)) : buf.readUInt32LE(e + 4);
        const vpos = e + (big ? 12 : 8);
        tags.set(buf.readUInt16LE(e), { typ: buf.readUInt16LE(e + 2), count, raw: buf.subarray(vpos, vpos + inline) });
      }
      return [tags, ptr(buf, start + entry * n)];
    };

    const value = async (tags, tag, dflt = undefined) => {
      const t = tags.get(tag);
      if (!t) return dflt;
      const size = TYPE_SIZE[t.typ] * t.count;
      const raw = size > t.raw.length ? await bytesAt(ptr(t.raw, 0), size) : t.raw;
      if (t.typ === 2) return raw.toString('latin1', 0, t.count).replace(/\0+$/, '');
      const vals = Array.from({ length: t.count }, (_, i) => readScalar(raw, i * TYPE_SIZE[t.typ], t.typ));
      return t.count > 1 ? vals : vals[0];
    };

    // File position and entry size of an offsets/counts array; null when stored inline.
    const arrayPos = (tags, tag) => {
      const t = tags.get(tag);
      const size = TYPE_SIZE[t.typ];
      return size * t.count <= t.raw.length ? [null, size] : [ptr(t.raw, 0), size];
    };

    this.levels = [];
    let off = ptr(head, big ? 8 : 4);
    let width0;
    while (off) {
      const [tags, nxt] = await readIfd(off);
      off = nxt;
      if (!tags.has(322)) throw new ProviderError('El TIFF no está teselado (no es COG)');
      if (!this.levels.length) {
        if ((await value(tags, 258)) !== 32 || (await value(tags, 339)) !== 3) throw new ProviderError('Se esperaba una banda float32');
        this.compression = await value(tags, 259, 1);
        this.predictor = await value(tags, 317, 1);
        if (![1, 8, 32946].includes(this.compression) || ![1, 2, 3].includes(this.predictor)) {
          throw new ProviderError(`Compresión/predictor no soportado: ${this.compression}/${this.predictor}`);
        }
        this.pixel = (await value(tags, 33550)).slice(0, 2);
        const tie = await value(tags, 33922);
        this.origin = [tie[3] - tie[0] * this.pixel[0], tie[4] + tie[1] * this.pixel[1]];
        const nodata = await value(tags, 42113);
        this.nodata = nodata === undefined || nodata === '' ? null : parseFloat(nodata);
        width0 = await value(tags, 256);
      } else if ((await value(tags, 254, 0)) & 4) {
        continue; // mask IFD
      }
      const [op, osz] = arrayPos(tags, 324);
      const [cp, csz] = arrayPos(tags, 325);
      if (op === null || cp === null) {
        if (!this.levels.length) throw new ProviderError('COG de un único tile: no soportado');
        break; // remaining overviews are too small to matter
      }
      const w = await value(tags, 256);
      const tileW = await value(tags, 322);
      this.levels.push({
        width: w, height: await value(tags, 257), tileW, tileH: await value(tags, 323),
        offsetsPos: op, offsetsSize: osz, countsPos: cp, countsSize: csz, scale: width0 / w,
        tilesAcross: Math.ceil(w / tileW),
      });
    }
    const l0 = this.levels[0];
    this.bounds = [this.origin[0], this.origin[1] - l0.height * this.pixel[1], this.origin[0] + l0.width * this.pixel[0], this.origin[1]];
  }

  get resolution() { return this.pixel[0]; }

  // Coarsest overview whose pixel is not larger than stepM.
  levelFor(stepM) {
    let best = 0;
    this.levels.forEach((lv, i) => { if (lv.scale * this.resolution <= stepM + 1e-9) best = i; });
    return best;
  }

  async fetchCompressed(level, index) {
    const file = this.disk && path.join(this.disk, `${level}_${index}.bin`);
    if (file && fs.existsSync(file)) return fs.promises.readFile(file);
    const lv = this.levels[level];
    const uint = (b) => (b.length === 8 ? Number(b.readBigUInt64LE(0)) : b.readUIntLE(0, b.length));
    const [o, c] = await Promise.all([
      this.fetchRange(this.url, lv.offsetsPos + index * lv.offsetsSize, lv.offsetsSize),
      this.fetchRange(this.url, lv.countsPos + index * lv.countsSize, lv.countsSize),
    ]);
    const count = uint(c);
    if (count === 0) return null;
    const data = await this.fetchRange(this.url, uint(o), count);
    if (file) {
      await fs.promises.mkdir(path.dirname(file), { recursive: true });
      const tmp = `${file}.${process.pid}.tmp`;
      await fs.promises.writeFile(tmp, data);
      await fs.promises.rename(tmp, file);
    }
    return data;
  }

  decode(level, data) {
    const { tileW, tileH } = this.levels[level];
    const n = tileW * tileH;
    const out = new Float32Array(n);
    if (data === null) return out.fill(NaN);
    const raw = this.compression === 1 ? data : zlib.inflateSync(data);
    if (this.predictor === 2) {
      // Horizontal differencing on the 32-bit words.
      const u = new Uint32Array(out.buffer);
      for (let r = 0; r < tileH; r++) {
        let acc = 0;
        for (let c = 0; c < tileW; c++) {
          acc = (acc + raw.readUInt32LE((r * tileW + c) * 4)) >>> 0;
          u[r * tileW + c] = acc;
        }
      }
    } else if (this.predictor === 3) {
      // Floating-point predictor: byte differencing, then bytes regrouped big-endian per plane.
      const bytes = new Uint8Array(tileW * 4);
      const view = new DataView(out.buffer);
      for (let r = 0; r < tileH; r++) {
        let acc = 0;
        for (let i = 0; i < tileW * 4; i++) { acc = (acc + raw[r * tileW * 4 + i]) & 0xff; bytes[i] = acc; }
        for (let c = 0; c < tileW; c++) {
          for (let b = 0; b < 4; b++) view.setUint8((r * tileW + c) * 4 + b, bytes[(3 - b) * tileW + c]);
        }
      }
    } else {
      for (let i = 0; i < n; i++) out[i] = raw.readFloatLE(i * 4);
    }
    const nodata = this.nodata === null ? null : Math.fround(this.nodata);
    for (let i = 0; i < n; i++) if (out[i] === nodata || out[i] < -1000) out[i] = NaN;
    return out;
  }

  async tile(level, index) {
    const key = `${level}_${index}`;
    if (this.tiles.has(key)) {
      const arr = this.tiles.get(key);
      this.tiles.delete(key);
      this.tiles.set(key, arr);
      return arr;
    }
    if (!this.pending.has(key)) {
      this.pending.set(key, this.fetchCompressed(level, index).then((d) => this.decode(level, d)).finally(() => this.pending.delete(key)));
    }
    const arr = await this.pending.get(key);
    this.tiles.set(key, arr);
    while (this.tiles.size > this.memoryTiles) this.tiles.delete(this.tiles.keys().next().value);
    return arr;
  }

  // Nearest-pixel values at UTM coordinates (NaN = no data / outside).
  async sample(easting, northing, level = 0) {
    const lv = this.levels[level];
    const px = this.pixel[0] * lv.scale;
    const py = this.pixel[1] * lv.scale;
    const n = easting.length;
    const out = new Float32Array(n).fill(NaN);
    const tidx = new Int32Array(n).fill(-1);
    const pix = new Int32Array(n);
    const wanted = new Set();
    for (let i = 0; i < n; i++) {
      const col = Math.floor((easting[i] - this.origin[0]) / px);
      const row = Math.floor((this.origin[1] - northing[i]) / py);
      if (col < 0 || col >= lv.width || row < 0 || row >= lv.height) continue;
      tidx[i] = Math.floor(row / lv.tileH) * lv.tilesAcross + Math.floor(col / lv.tileW);
      pix[i] = (row % lv.tileH) * lv.tileW + (col % lv.tileW);
      wanted.add(tidx[i]);
    }
    if (wanted.size > 400) throw new ProviderError(`Demasiados tiles (${wanted.size}); reduce el área o aumenta el paso`);
    const ids = [...wanted];
    const arrays = new Map((await pool(ids, 6, async (t) => [t, await this.tile(level, t)])));
    for (let i = 0; i < n; i++) if (tidx[i] >= 0) out[i] = arrays.get(tidx[i])[pix[i]];
    return out;
  }
}

module.exports = { CogReader };
