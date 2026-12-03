import math
import unittest

from linkcalculator.analysis import analyse
from linkcalculator.geo import earth_bulge_m, fresnel_radius_m, fspl_db, haversine_m, sample_path
from linkcalculator.providers import parse_asc

MULTIPART = """
--wcs
Content-Type: application/asc
Content-ID: coverage/out.asc

ncols        3
nrows        2
xllcorner    2.000000000000
yllcorner    41.000000000000
dx           0.001
dy           0.0005
 1.0 2.0 3.0
 4.0 -32767 6.0
--wcs--
"""


class GeoTests(unittest.TestCase):
    def test_haversine_one_degree_latitude(self):
        self.assertAlmostEqual(haversine_m(41, 2, 42, 2), 111_195, delta=10)

    def test_sample_path_endpoints_and_step(self):
        pts = sample_path(41.0, 2.0, 41.0, 2.01, 10)
        self.assertEqual(pts[0][1:], (41.0, 2.0))
        self.assertAlmostEqual(pts[-1][1], 41.0, places=9)
        self.assertAlmostEqual(pts[-1][2], 2.01, places=9)
        self.assertTrue(all(b[0] - a[0] <= 10 for a, b in zip(pts, pts[1:])))

    def test_bulge_midpoint_10km(self):
        # Classic rule: ~1.47 m at the middle of a 10 km hop with k=4/3
        self.assertAlmostEqual(earth_bulge_m(5000, 5000, 4 / 3), 1.47, delta=0.01)

    def test_fresnel_radius(self):
        # 1 km hop at 5.8 GHz: r = sqrt(lambda * 500*500/1000) ~ 3.6 m
        self.assertAlmostEqual(fresnel_radius_m(500, 500, 5.8e9), 3.595, delta=0.01)
        self.assertEqual(fresnel_radius_m(0, 1000, 5.8e9), 0.0)

    def test_fspl(self):
        self.assertAlmostEqual(fspl_db(1000, 2.4e9), 100.0, delta=0.1)


class AscTests(unittest.TestCase):
    def test_parse_multipart_and_lookup(self):
        g = parse_asc(MULTIPART.encode())
        self.assertEqual((g.ncols, g.nrows), (3, 2))
        # top row (north) is the first row in the file
        self.assertEqual(g.value_at(41.0008, 2.0005), 1.0)
        self.assertEqual(g.value_at(41.0002, 2.0025), 6.0)
        self.assertIsNone(g.value_at(41.0002, 2.0015))  # nodata
        self.assertIsNone(g.value_at(40.9, 2.0005))  # outside


class AnalysisTests(unittest.TestCase):
    def flat(self, heights):
        n = len(heights) - 1
        return [(i * 100.0, 41.0, 2.0, h) for i, h in enumerate(heights)]

    def test_clear_link(self):
        res = analyse(self.flat([10, 10, 10, 10, 10]), 30, 30, 5.8e9)
        self.assertTrue(res.los_clear)
        self.assertTrue(res.fresnel_clear)
        self.assertEqual(res.obstructions, [])

    def test_blocked_link(self):
        res = analyse(self.flat([10, 10, 40, 41, 10, 10]), 30, 30, 5.8e9)
        self.assertFalse(res.los_clear)
        self.assertEqual(res.obstructions[0][:2], (200.0, 300.0))
        self.assertAlmostEqual(res.obstructions[0][2], 11.0, delta=0.1)
        self.assertAlmostEqual(res.raise_for_los_m, 11.0, delta=0.1)
        self.assertGreater(res.raise_for_fresnel_m, res.raise_for_los_m)
        self.assertEqual(res.worst.dist_m, 300.0)
        self.assertLess(res.worst.clearance_m, -10)

    def test_fresnel_invaded_but_los_clear(self):
        # obstacle 1 m under the line at the middle of a 400 m hop (F1 ~ 2.3 m)
        res = analyse(self.flat([0, 0, 29, 0, 0]), 30, 30, 5.8e9)
        self.assertTrue(res.los_clear)
        self.assertFalse(res.fresnel_clear)

    def test_endpoints_ignored(self):
        res = analyse(self.flat([100, 0, 0, 100]), 30, 30, 5.8e9)
        self.assertTrue(res.los_clear)

    def test_missing_data_counted(self):
        res = analyse(self.flat([0, None, 0, 0]), 30, 30, 5.8e9)
        self.assertEqual(res.missing, 1)
        self.assertTrue(math.isclose(res.distance_m, 300))


if __name__ == "__main__":
    unittest.main()
