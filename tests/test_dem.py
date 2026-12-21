"""Tests for the DEM tile index (no raster data needed)."""
import tempfile
import unittest
from pathlib import Path

from rfgap.dem import Ground, default_dem_dir


class DemIndexTests(unittest.TestCase):
    def test_indexes_tile_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("Copernicus_DSM_COG_10_N03_00_E101_00_DEM.tif",
                         "Copernicus_DSM_COG_10_S01_00_E105_00_DEM.tif",
                         "not_a_tile.tif"):
                (Path(tmp) / name).touch()
            g = Ground(tmp)
            self.assertTrue(g.available)
            self.assertTrue(g.has_cover(3.5, 101.5))
            self.assertTrue(g.has_cover(-0.5, 105.2))
            self.assertFalse(g.has_cover(10.0, 10.0))

    def test_no_cover_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            g = Ground(tmp)
            self.assertFalse(g.available)
            self.assertIsNone(g.elevation(3.0, 101.0))

    def test_empty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(Ground(tmp).available)

    def test_default_dir_is_a_path(self):
        self.assertIsInstance(default_dem_dir(), Path)

    def test_close_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            g = Ground(tmp)
            g.close()
            g.close()
            self.assertEqual(dict(g._open), {})


if __name__ == "__main__":
    unittest.main()
