"""Minimal Cloud-Optimized GeoTIFF reader over HTTP range requests.

Supports what the ICGC elevation COGs use: BigTIFF or classic TIFF, tiled,
one float32 band, DEFLATE or no compression, predictor 1 or 2, overviews.
Tiles are cached in memory (LRU) and, compressed, on disk.
"""

from __future__ import annotations

import hashlib
import os
import struct
import threading
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .net import ProviderError, http_get_range

_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 16: 8, 17: 8, 18: 8}
_TYPE_FMT = {1: "B", 3: "H", 4: "I", 8: "h", 9: "i", 11: "f", 12: "d", 16: "Q", 17: "q", 18: "Q"}


def _cache_dir() -> Path:
    base = os.environ.get("LINKCALC_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "linkcalculator")
    return Path(base)


@dataclass
class _Level:
    width: int
    height: int
    tile_w: int
    tile_h: int
    offsets_pos: int  # file position of TileOffsets array
    offsets_size: int  # bytes per entry
    counts_pos: int
    counts_size: int
    scale: float  # pixel size relative to level 0

    @property
    def tiles_across(self) -> int:
        return (self.width + self.tile_w - 1) // self.tile_w


class CogReader:
    def __init__(self, url: str, memory_tiles: int = 96, disk_cache: bool = True):
        self.url = url
        self._lock = threading.Lock()
        self._tiles: OrderedDict[tuple[int, int], np.ndarray] = OrderedDict()
        self._memory_tiles = memory_tiles
        self._disk = _cache_dir() / hashlib.sha1(url.encode()).hexdigest()[:16] if disk_cache else None
        self._read_header()

    # -- header -------------------------------------------------------------
    def _read_header(self) -> None:
        head = http_get_range(self.url, 0, 65536)
        if head[:2] != b"II":
            raise ProviderError("Solo se soportan TIFF little-endian")
        version = struct.unpack("<H", head[2:4])[0]
        big = version == 43
        self._big = big
        first = struct.unpack("<Q", head[8:16])[0] if big else struct.unpack("<I", head[4:8])[0]

        def read_ifd(off: int) -> tuple[dict[int, tuple[int, int, bytes]], int]:
            buf = head if off + 4096 <= len(head) else http_get_range(self.url, off, 4096)
            o = off if buf is head else 0
            if big:
                n = struct.unpack("<Q", buf[o:o + 8])[0]
                entry, start, inline = 20, o + 8, 8
            else:
                n = struct.unpack("<H", buf[o:o + 2])[0]
                entry, start, inline = 12, o + 2, 4
            tags = {}
            for i in range(n):
                e = start + entry * i
                tag, typ = struct.unpack("<HH", buf[e:e + 4])
                count = struct.unpack("<Q" if big else "<I", buf[e + 4:e + 4 + (8 if big else 4)])[0]
                vpos = e + (12 if big else 8)
                tags[tag] = (typ, count, buf[vpos:vpos + inline])
            nxt_pos = start + entry * n
            nxt = struct.unpack("<Q" if big else "<I", buf[nxt_pos:nxt_pos + (8 if big else 4)])[0]
            return tags, nxt

        def value(tags, tag, default=None):
            if tag not in tags:
                return default
            typ, count, raw = tags[tag]
            size = _TYPE_SIZE[typ] * count
            if size > len(raw):  # stored elsewhere: raw holds the offset
                pos = struct.unpack("<Q" if big else "<I", raw)[0]
                raw = head[pos:pos + size] if pos + size <= len(head) else http_get_range(self.url, pos, size)
            if typ == 2:
                return raw[:count].decode("ascii", "replace").rstrip("\x00")
            vals = struct.unpack("<" + _TYPE_FMT[typ] * count, raw[:size])
            return vals if count > 1 else vals[0]

        def array_pos(tags, tag):
            typ, count, raw = tags[tag]
            size = _TYPE_SIZE[typ]
            if size * count <= len(raw):
                return None, size  # array stored inline: only tiny single-tile overviews
            return struct.unpack("<Q" if big else "<I", raw)[0], size

        self.levels: list[_Level] = []
        off = first
        while off:
            tags, off = read_ifd(off)
            if 322 not in tags:
                raise ProviderError("El TIFF no está teselado (no es COG)")
            if not self.levels:
                if value(tags, 258) != 32 or value(tags, 339) != 3:
                    raise ProviderError("Se esperaba una banda float32")
                self.compression = value(tags, 259, 1)
                self.predictor = value(tags, 317, 1)
                if self.compression not in (1, 8, 32946) or self.predictor not in (1, 2, 3):
                    raise ProviderError(f"Compresión/predictor no soportado: {self.compression}/{self.predictor}")
                self.pixel = value(tags, 33550)[:2]
                tie = value(tags, 33922)
                self.origin = (tie[3] - tie[0] * self.pixel[0], tie[4] + tie[1] * self.pixel[1])
                nodata = value(tags, 42113)
                self.nodata = float(nodata) if nodata not in (None, "") else None
                width0 = value(tags, 256)
            elif value(tags, 254, 0) & 4:  # mask IFD
                continue
            op, osz = array_pos(tags, 324)
            cp, csz = array_pos(tags, 325)
            if op is None or cp is None:
                if not self.levels:
                    raise ProviderError("COG de un único tile: no soportado")
                break  # remaining overviews are too small to matter
            w = value(tags, 256)
            self.levels.append(_Level(w, value(tags, 257), value(tags, 322), value(tags, 323),
                                      op, osz, cp, csz, width0 / w))
        w0 = self.levels[0]
        self.bounds = (self.origin[0], self.origin[1] - w0.height * self.pixel[1],
                       self.origin[0] + w0.width * self.pixel[0], self.origin[1])

    @property
    def resolution(self) -> float:
        return self.pixel[0]

    def level_for(self, step_m: float) -> int:
        """Coarsest overview whose pixel is not larger than ``step_m``."""
        best = 0
        for i, lv in enumerate(self.levels):
            if lv.scale * self.resolution <= step_m + 1e-9:
                best = i
        return best

    # -- tiles ----------------------------------------------------------------
    def _tile_location(self, level: int, index: int) -> tuple[int, int]:
        lv = self.levels[level]
        o = http_get_range(self.url, lv.offsets_pos + index * lv.offsets_size, lv.offsets_size)
        c = http_get_range(self.url, lv.counts_pos + index * lv.counts_size, lv.counts_size)
        return int.from_bytes(o, "little"), int.from_bytes(c, "little")

    def _fetch_compressed(self, level: int, index: int) -> bytes | None:
        path = self._disk / f"{level}_{index}.bin" if self._disk else None
        if path and path.exists():
            return path.read_bytes()
        offset, count = self._tile_location(level, index)
        if count == 0:
            return None
        data = http_get_range(self.url, offset, count)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return data

    def _decode(self, level: int, data: bytes | None) -> np.ndarray:
        lv = self.levels[level]
        if data is None:
            return np.full((lv.tile_h, lv.tile_w), np.nan, dtype=np.float32)
        raw = zlib.decompress(data) if self.compression in (8, 32946) else data
        if self.predictor == 2:
            arr = np.frombuffer(raw, dtype="<u4").reshape(lv.tile_h, lv.tile_w)
            arr = np.cumsum(arr, axis=1, dtype=np.uint32).view("<f4")
        elif self.predictor == 3:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(lv.tile_h, lv.tile_w * 4)
            b = np.cumsum(b, axis=1, dtype=np.uint8).reshape(lv.tile_h, 4, lv.tile_w)
            arr = b.transpose(0, 2, 1)[:, :, ::-1].copy().view("<f4").reshape(lv.tile_h, lv.tile_w)
        else:
            arr = np.frombuffer(raw, dtype="<f4").reshape(lv.tile_h, lv.tile_w)
        arr = arr.astype(np.float32, copy=True)
        if self.nodata is not None:
            arr[arr == self.nodata] = np.nan
        arr[arr < -1000] = np.nan
        return arr

    def tile(self, level: int, index: int) -> np.ndarray:
        key = (level, index)
        with self._lock:
            if key in self._tiles:
                self._tiles.move_to_end(key)
                return self._tiles[key]
        arr = self._decode(level, self._fetch_compressed(level, index))
        with self._lock:
            self._tiles[key] = arr
            while len(self._tiles) > self._memory_tiles:
                self._tiles.popitem(last=False)
        return arr

    # -- sampling ---------------------------------------------------------------
    def sample(self, easting: np.ndarray, northing: np.ndarray, level: int = 0) -> np.ndarray:
        """Nearest-pixel values at UTM coordinates (NaN = no data / outside)."""
        lv = self.levels[level]
        px = self.pixel[0] * lv.scale
        py = self.pixel[1] * lv.scale
        col = np.floor((np.asarray(easting) - self.origin[0]) / px).astype(np.int64)
        row = np.floor((self.origin[1] - np.asarray(northing)) / py).astype(np.int64)
        out = np.full(col.shape, np.nan, dtype=np.float32)
        inside = (col >= 0) & (col < lv.width) & (row >= 0) & (row < lv.height)
        tidx = np.where(inside, (row // lv.tile_h) * lv.tiles_across + col // lv.tile_w, -1)
        wanted = [int(t) for t in np.unique(tidx[inside])]
        if len(wanted) > 400:
            raise ProviderError(f"Demasiados tiles ({len(wanted)}); reduce el área o aumenta el paso")
        with ThreadPoolExecutor(max_workers=6) as pool:
            tiles = dict(zip(wanted, pool.map(lambda t: self.tile(level, t), wanted)))
        for t, arr in tiles.items():
            m = tidx == t
            out[m] = arr[row[m] % lv.tile_h, col[m] % lv.tile_w]
        return out
