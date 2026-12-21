"""Tests for the building-height surface layer."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from rfgap.surface import (
    HeightRaster,
    load_height_npz,
    merge_surface,
    point_in_polygon,
    rasterize_polygons,
    save_height_npz,
)

SQUARE = np.array([[0.0, 0.0], [0.0, 1.0], [1.0, 1.0], [1.0, 0.0]])


class HeightRasterTests(unittest.TestCase):
    def make(self):
        return HeightRaster(west=0.0, south=0.0, east=1.0, north=1.0,
                            heights_m=np.array([[10.0, 20.0],
                                                [30.0, 40.0]]))

    def test_corners_and_centre(self):
        r = self.make()
        self.assertAlmostEqual(r.sample(1.0, 0.0), 10.0)  # NW
        self.assertAlmostEqual(r.sample(1.0, 1.0), 20.0)  # NE
        self.assertAlmostEqual(r.sample(0.0, 0.0), 30.0)  # SW
        self.assertAlmostEqual(r.sample(0.0, 1.0), 40.0)  # SE
        self.assertAlmostEqual(r.sample(0.5, 0.5), 25.0)

    def test_outside_is_zero(self):
        r = self.make()
        self.assertEqual(r.sample(2.0, 0.5), 0.0)
        self.assertEqual(r.sample(0.5, -0.1), 0.0)

    def test_vector_input(self):
        out = self.make().sample([1.0, 0.5], [0.0, 0.5])
        np.testing.assert_allclose(out, [10.0, 25.0])

    def test_validation(self):
        with self.assertRaises(ValueError):
            HeightRaster(0, 0, 1, 1, np.array([1.0, 2.0]))
        with self.assertRaises(ValueError):
            HeightRaster(1, 0, 1, 1, np.zeros((2, 2)))

    def test_single_row_raster(self):
        r = HeightRaster(0, 0, 1, 0.0001, np.array([[5.0, 15.0]]))
        self.assertAlmostEqual(r.sample(0.0, 0.5), 10.0)


class MergeTests(unittest.TestCase):
    def test_agl(self):
        t = np.array([100.0, 50.0])
        b = np.array([10.0, -5.0])
        np.testing.assert_allclose(merge_surface(t, b), [110.0, 50.0])

    def test_absolute(self):
        t = np.array([100.0, 50.0])
        b = np.array([120.0, 40.0])
        np.testing.assert_allclose(merge_surface(t, b, mode="absolute"),
                                   [120.0, 50.0])

    def test_shape_mismatch(self):
        with self.assertRaises(ValueError):
            merge_surface(np.zeros(3), np.zeros(2))

    def test_unknown_mode(self):
        with self.assertRaises(ValueError):
            merge_surface(np.zeros(3), np.zeros(3), mode="esri")


class PolygonTests(unittest.TestCase):
    def test_point_in_polygon(self):
        inside = point_in_polygon(np.array([0.5, 2.0]),
                                  np.array([0.5, 0.5]), SQUARE)
        np.testing.assert_array_equal(inside, [True, False])

    def test_bad_ring(self):
        with self.assertRaises(ValueError):
            point_in_polygon(0.5, 0.5, np.array([[0.0, 0.0], [1.0, 1.0]]))

    def test_rasterize_keeps_tallest(self):
        low = (SQUARE, 10.0)
        tall = (SQUARE + 0.5, 30.0)
        r = rasterize_polygons([low, tall], 0.0, 0.0, 2.0, 2.0, nx=21, ny=21)
        self.assertAlmostEqual(r.heights_m.max(), 30.0)
        self.assertAlmostEqual(r.sample(0.25, 0.25), 10.0)
        self.assertAlmostEqual(r.sample(1.25, 1.25), 30.0)
        self.assertAlmostEqual(r.sample(0.75, 0.75), 30.0)
        self.assertEqual(r.sample(1.8, 0.2), 0.0)

    def test_rasterize_ignores_non_positive(self):
        r = rasterize_polygons([(SQUARE, 0.0)], 0.0, 0.0, 1.0, 1.0, 5, 5)
        self.assertEqual(r.heights_m.max(), 0.0)

    def test_npz_round_trip(self):
        r = rasterize_polygons([(SQUARE, 12.5)], 0.0, 0.0, 1.0, 1.0, 7, 7)
        with tempfile.TemporaryDirectory() as tmp:
            path = save_height_npz(Path(tmp) / "h.npz", r)
            again = load_height_npz(path)
        self.assertEqual(again.shape, r.shape)
        np.testing.assert_allclose(again.heights_m, r.heights_m)
        self.assertAlmostEqual(again.west, r.west)
        self.assertAlmostEqual(again.north, r.north)


if __name__ == "__main__":
    unittest.main()
