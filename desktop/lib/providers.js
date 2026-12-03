'use strict';
// The elevation source: the ICGC 1 m Cloud-Optimized GeoTIFFs (EPSG:25831), read by
// HTTP ranges. Surface: the yearly photogrammetric MDS, the most recent one;
// terrain: the LiDAR MDT. They cover Catalonia only.

const { CogReader } = require('./cog');
const { ProviderError } = require('./net');
const { toUtm } = require('./utm');

const BASE = 'https://datacloud.icgc.cat/datacloud';
const SURFACE = `${BASE}/model-superficies/vigent/tif_unzip/model-superficies-correlacio-catalunya-1m.tif`;
const GROUND = `${BASE}/model-elevacions-terreny/vigent/tif_unzip/model-elevacions-terreny-lidar-catalunya-1m.tif`;
const readers = new Map(); // url -> Promise<CogReader>

const nanToNull = (v) => (Number.isNaN(v) ? null : v);

class IcgcProvider {
  constructor(opts = {}) {
    this.description = 'ICGC MDS 1 m (correlación, última)';
    this.resolution = 1.0;
    this.utmZone = 31;
    this.opts = opts;
  }

  reader(url) {
    if (!readers.has(url)) {
      const p = CogReader.open(url, this.opts);
      p.catch(() => readers.delete(url)); // a failed open is retried next time
      readers.set(url, p);
    }
    return readers.get(url);
  }

  toXy(lat, lon) { return toUtm(lat, lon, this.utmZone); }

  async covers(points) {
    const b = (await this.reader(SURFACE)).bounds;
    return points.map((p) => this.toXy(...p)).every(([e, n]) => b[0] <= e && e <= b[2] && b[1] <= n && n <= b[3]);
  }

  async surfaceXy(e, n, stepM = null) {
    const r = await this.reader(SURFACE);
    return r.sample(e, n, r.levelFor(stepM || 1.0));
  }

  async surface(points) {
    const xy = points.map((p) => this.toXy(...p));
    return Array.from(await this.surfaceXy(xy.map((p) => p[0]), xy.map((p) => p[1])), nanToNull);
  }

  async ground(points) {
    const r = await this.reader(GROUND);
    const xy = points.map((p) => this.toXy(...p));
    return Array.from(await r.sample(xy.map((p) => p[0]), xy.map((p) => p[1])), nanToNull);
  }
}

async function makeProvider(points, opts = {}) {
  const icgc = new IcgcProvider(opts);
  if (!(await icgc.covers(points)) || (await icgc.surface(points)).some((v) => v === null)) {
    throw new ProviderError('Fuera de la cobertura del ICGC: el modelo de 1 m solo cubre Cataluña.');
  }
  return icgc;
}

module.exports = { IcgcProvider, makeProvider };
