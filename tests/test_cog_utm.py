import struct
import unittest
import zlib
from unittest import mock

import numpy as np

from linkcalculator import cog
from linkcalculator.utm import from_utm, to_utm


def make_cog(data: np.ndarray, tile: int, origin=(1000.0, 2000.0), pixel=1.0, nodata=-9999) -> bytes:
    """Classic little-endian tiled float32 TIFF, DEFLATE + predictor 2, with GeoTIFF tags."""
    h, w = data.shape
    tiles = []
    for ty in range(0, h, tile):
        for tx in range(0, w, tile):
            block = np.full((tile, tile), nodata, dtype="<f4")
            part = data[ty:ty + tile, tx:tx + tile]
            block[:part.shape[0], :part.shape[1]] = part
            u = block.view("<u4")
            diff = np.diff(u, axis=1, prepend=np.zeros((tile, 1), dtype=np.uint32)).astype(np.uint32)
            tiles.append(zlib.compress(diff.tobytes()))
    nd = str(nodata).encode() + b"\x00"
    entries = [  # tag, type, count, value(bytes)
        (256, 3, 1, struct.pack("<H", w)), (257, 3, 1, struct.pack("<H", h)),
        (258, 3, 1, struct.pack("<H", 32)), (259, 3, 1, struct.pack("<H", 8)),
        (277, 3, 1, struct.pack("<H", 1)), (317, 3, 1, struct.pack("<H", 2)),
        (322, 3, 1, struct.pack("<H", tile)), (323, 3, 1, struct.pack("<H", tile)),
        (324, 4, len(tiles), None), (325, 4, len(tiles), struct.pack("<" + "I" * len(tiles), *map(len, tiles))),
        (339, 3, 1, struct.pack("<H", 3)),
        (33550, 12, 3, struct.pack("<3d", pixel, pixel, 0)),
        (33922, 12, 6, struct.pack("<6d", 0, 0, 0, origin[0], origin[1], 0)),
        (42113, 2, len(nd), nd),
    ]
    ifd_off = 8
    ifd_size = 2 + 12 * len(entries) + 4
    extra_off = ifd_off + ifd_size
    extra = b""
    offsets_pos = None
    resolved = []
    for tag, typ, count, val in entries:
        if tag == 324:
            offsets_pos = extra_off + len(extra)
            extra += b"\x00" * (4 * count)
            resolved.append((tag, typ, count, struct.pack("<I", offsets_pos)))
        elif len(val) > 4:
            resolved.append((tag, typ, count, struct.pack("<I", extra_off + len(extra))))
            extra += val
        else:
            resolved.append((tag, typ, count, val.ljust(4, b"\x00")))
    data_off = extra_off + len(extra)
    tile_offsets, pos = [], data_off
    for t in tiles:
        tile_offsets.append(pos)
        pos += len(t)
    rel = offsets_pos - extra_off
    extra = extra[:rel] + struct.pack("<" + "I" * len(tiles), *tile_offsets) + extra[rel + 4 * len(tiles):]
    out = b"II" + struct.pack("<HI", 42, ifd_off) + struct.pack("<H", len(resolved))
    for tag, typ, count, val in resolved:
        out += struct.pack("<HHI", tag, typ, count) + val
    out += struct.pack("<I", 0) + extra + b"".join(tiles)
    return out


class CogTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        self.data = (rng.random((40, 50)) * 300 - 20).astype(np.float32)
        self.data[5, 7] = -9999
        self.blob = make_cog(self.data, tile=16)
        fake = lambda url, start, length: self.blob[start:start + length]  # noqa: E731
        patcher = mock.patch.object(cog, "http_get_range", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_header(self):
        r = cog.CogReader("mem://x", disk_cache=False)
        self.assertEqual(r.bounds, (1000.0, 1960.0, 1050.0, 2000.0))
        self.assertEqual(r.nodata, -9999.0)

    def test_sample_matches_source(self):
        r = cog.CogReader("mem://x", disk_cache=False)
        rows = np.array([0, 15, 16, 39, 20, 5])
        cols = np.array([0, 15, 16, 49, 33, 7])
        e = 1000 + cols + 0.5
        n = 2000 - rows - 0.5
        got = r.sample(e, n)
        np.testing.assert_allclose(got[:5], self.data[rows[:5], cols[:5]], rtol=0, atol=0)
        self.assertTrue(np.isnan(got[5]))  # nodata
        self.assertTrue(np.isnan(r.sample(np.array([999.0]), np.array([1999.0]))[0]))  # outside


class UtmTests(unittest.TestCase):
    def test_roundtrip(self):
        for lat, lon, zone in [(41.363400, 2.166000, 31), (40.4168, -3.7038, 30), (42.7, 0.7, 31), (36.5, -6.3, 30)]:
            e, n = to_utm(lat, lon, zone)
            la, lo = from_utm(e, n, zone)
            self.assertAlmostEqual(la, lat, places=8)
            self.assertAlmostEqual(lo, lon, places=8)

    def test_central_meridian(self):
        e, n = to_utm(0.0, 3.0, 31)
        self.assertAlmostEqual(e, 500000.0, places=3)
        self.assertAlmostEqual(n, 0.0, places=3)
        # 45N on the central meridian: k0 * meridian arc (GRS80) = 4982950.4 m
        self.assertAlmostEqual(to_utm(45.0, 3.0, 31)[1], 4982950.4, delta=0.1)


if __name__ == "__main__":
    unittest.main()
