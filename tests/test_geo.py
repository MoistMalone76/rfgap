"""Tests for great-circle geometry (vendored from adsim)."""
import unittest

import numpy as np

from rfgap.geo import great_circle, haversine_km


class GeoTests(unittest.TestCase):
    def test_haversine_one_degree_lat(self):
        d = haversine_km(0.0, 0.0, 1.0, 0.0)
        self.assertAlmostEqual(d, 111.195, places=2)

    def test_haversine_symmetric(self):
        a = haversine_km(3.139, 101.687, 3.179, 101.707)
        b = haversine_km(3.179, 101.707, 3.139, 101.687)
        self.assertAlmostEqual(a, b)

    def test_great_circle_endpoints(self):
        lats, lons = great_circle(3.139, 101.687, 3.179, 101.707, 11)
        self.assertEqual(lats.size, 11)
        self.assertAlmostEqual(lats[0], 3.139)
        self.assertAlmostEqual(lons[0], 101.687)
        self.assertAlmostEqual(lats[-1], 3.179)
        self.assertAlmostEqual(lons[-1], 101.707)

    def test_great_circle_length_matches_haversine(self):
        lat0, lon0, lat1, lon1 = 3.139, 101.687, 4.0, 102.0
        lats, lons = great_circle(lat0, lon0, lat1, lon1, 201)
        length = sum(haversine_km(lats[i], lons[i], lats[i + 1], lons[i + 1])
                     for i in range(200))
        self.assertAlmostEqual(length, haversine_km(lat0, lon0, lat1, lon1),
                               places=3)

    def test_degenerate_point(self):
        lats, lons = great_circle(1.0, 2.0, 1.0, 2.0, 5)
        np.testing.assert_allclose(lats, 1.0)
        np.testing.assert_allclose(lons, 2.0)

    def test_n_validation(self):
        with self.assertRaises(ValueError):
            great_circle(0, 0, 1, 1, 1)


if __name__ == "__main__":
    unittest.main()
