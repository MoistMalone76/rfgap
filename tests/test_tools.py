"""Tests for the command-line tools."""
import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def load_tool(name):
    path = ROOT / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"tool_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FlatGround:
    available = True
    dir = "fake"

    def has_cover(self, lat, lon):
        return True

    def elevation(self, lat, lon):
        return 0.0

    def elevations(self, lats, lons):
        return np.zeros(np.broadcast(lats, lons).shape)


class NoCoverGround(FlatGround):
    def has_cover(self, lat, lon):
        return False


class ToolGroundwaveTests(unittest.TestCase):
    def test_profile_skips_groundwave_above_30_mhz(self):
        mod = load_tool("profile")
        argv = ["profile.py", "--lat", "3.139", "--lon", "101.687",
                "--bearing", "90", "--range-km", "2",
                "--frequency-mhz", "127", "--groundwave", "--no-buildings"]
        out = io.StringIO()
        with mock.patch.object(mod, "Ground", FlatGround), \
                mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(out):
            rc = mod.main()
        self.assertEqual(rc, 0)
        self.assertIn("only valid up to 30 MHz", out.getvalue())

    def test_profile_checks_base_dem_before_short_path(self):
        mod = load_tool("profile")
        argv = ["profile.py", "--lat", "40.0", "--lon", "40.0",
                "--bearing", "90", "--range-km", "0", "--no-buildings"]
        err = io.StringIO()
        with mock.patch.object(mod, "Ground", NoCoverGround), \
                mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stderr(err):
            rc = mod.main()
        self.assertEqual(rc, 1)
        self.assertIn("no DEM tile covers the base at 40.0000, 40.0000",
                      err.getvalue())
        self.assertNotIn("path is too short", err.getvalue())

    def test_gap_grid_skips_groundwave_above_30_mhz(self):
        mod = load_tool("gap_grid")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            argv = ["gap_grid.py", "--band", "vhf", "--groundwave",
                    "--max-range-km", "1", "--az-step-deg", "180",
                    "--range-step-km", "1", "--altitudes-m", "2",
                    "--dem-step-m", "500",
                    "--buildings", str(tmp_path / "none.npz"),
                    "--out", str(tmp_path / "grid.npz"),
                    "--geojson", str(tmp_path / "grid.geojson"),
                    "--report", ""]
            out = io.StringIO()
            with mock.patch.object(mod, "Ground", FlatGround), \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(out):
                rc = mod.main()
        self.assertEqual(rc, 0)
        self.assertIn("only valid up to 30 MHz", out.getvalue())

    def test_gap_grid_accepts_two_edge_method(self):
        mod = load_tool("gap_grid")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            argv = ["gap_grid.py", "--band", "vhf", "--method", "two_edge",
                    "--max-range-km", "1", "--az-step-deg", "180",
                    "--range-step-km", "1", "--altitudes-m", "2",
                    "--dem-step-m", "500",
                    "--buildings", str(tmp_path / "none.npz"),
                    "--out", str(tmp_path / "grid.npz"),
                    "--geojson", str(tmp_path / "grid.geojson"),
                    "--report", ""]
            out = io.StringIO()
            with mock.patch.object(mod, "Ground", FlatGround), \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(out):
                rc = mod.main()
        self.assertEqual(rc, 0)
        self.assertIn("two_edge", out.getvalue())


class FetchDemTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_tool("fetch_dem")

    def test_tile_name(self):
        self.assertEqual(self.mod.tile_name(3, 101),
                         "Copernicus_DSM_COG_10_N03_00_E101_00_DEM")
        self.assertEqual(self.mod.tile_name(-1, -103),
                         "Copernicus_DSM_COG_10_S01_00_W103_00_DEM")

    def test_tile_url(self):
        name = "Copernicus_DSM_COG_10_N03_00_E101_00_DEM"
        self.assertEqual(
            self.mod.tile_url(3, 101),
            f"https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif")

    def test_tile_range(self):
        self.assertEqual(self.mod.tile_range(3.139, 101.687, 0.0), [(3, 101)])
        tiles = self.mod.tile_range(3.139, 101.687, 120.0)
        self.assertEqual(len(tiles), 9)
        self.assertIn((2, 100), tiles)
        self.assertIn((4, 102), tiles)

    def test_radius_validation(self):
        with self.assertRaises(ValueError):
            self.mod.tile_range(3.0, 101.0, -1.0)

    def test_plan_skips_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = self.mod.tile_name(3, 101)
            (Path(tmp) / f"{name}.tif").touch()
            existing, missing = self.mod.plan_tiles(
                Path(tmp), self.mod.tile_range(3.139, 101.687, 0.0))
        self.assertEqual(len(existing), 1)
        self.assertEqual(missing, [])

    def test_dry_run_prints_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = ["fetch_dem.py", "--lat", "3.139", "--lon", "101.687",
                    "--radius-km", "0", "--out", tmp, "--dry-run"]
            out = io.StringIO()
            with mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(out):
                rc = self.mod.main()
        self.assertEqual(rc, 0)
        self.assertIn("Copernicus_DSM_COG_10_N03_00_E101_00_DEM.tif",
                      out.getvalue())

    def test_large_area_needs_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = ["fetch_dem.py", "--radius-km", "300", "--out", tmp]
            out = io.StringIO()
            with mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(out):
                rc = self.mod.main()
        self.assertEqual(rc, 2)  # refused before any network access
        self.assertIn("--yes", out.getvalue())


if __name__ == "__main__":
    unittest.main()
