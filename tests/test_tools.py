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


if __name__ == "__main__":
    unittest.main()
