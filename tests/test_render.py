"""Tests for the ASCII profile renderer."""
import unittest

import numpy as np

from rfgap.render import ascii_profile, _downsample


class DownsampleTests(unittest.TestCase):
    def test_keeps_max_per_column(self):
        v = np.array([0.0, 10.0, 0.0, 5.0, 0.0, 1.0, 0.0, 2.0])
        out = _downsample(v, 4, "max")
        self.assertEqual(out.size, 4)
        self.assertEqual(out[0], 10.0)
        self.assertEqual(out[1], 5.0)

    def test_widening_upsamples_length(self):
        v = np.array([1.0, 2.0, 3.0])
        self.assertEqual(_downsample(v, 9, "max").size, 9)


class AsciiProfileTests(unittest.TestCase):
    def make(self, **over):
        args = dict(distances_km=np.linspace(0, 10, 101),
                    surface_m=np.zeros(101),
                    los_m=np.linspace(30, 10, 101))
        args.update(over)
        return ascii_profile(**args)

    def test_row_count_and_markers(self):
        out = self.make(width=60, height=12)
        lines = out.splitlines()
        self.assertEqual(len(lines), 12 + 2)  # grid plus two scale lines
        self.assertIn("A", out)
        self.assertIn("T", out)
        self.assertIn(".", out)
        self.assertIn("#", out)

    def test_flat_ground_fills_bottom_row(self):
        out = self.make(width=40, height=8)
        grid = out.splitlines()[1:-1]
        self.assertEqual(grid[-1].strip("# "), "")
        self.assertIn("#", grid[-1])

    def test_ridge_draws_taller_column(self):
        z = np.zeros(101)
        z[50] = 200.0
        out = self.make(surface_m=z, los_m=np.full(101, 100.0),
                        width=41, height=10)
        self.assertIn("#", out)
        self.assertIn(".", out)

    def test_edges_draw_bars(self):
        z = np.zeros(101)
        z[50] = 200.0
        out = self.make(surface_m=z, los_m=np.full(101, 100.0),
                        edges=[50], width=41, height=12)
        self.assertIn("|", out)

    def test_target_and_tx_altitudes(self):
        out = self.make(tx_alt_m=50.0, rx_alt_m=5.0, width=40, height=10)
        self.assertIn("A", out)
        self.assertIn("T", out)

    def test_validation(self):
        with self.assertRaises(ValueError):
            ascii_profile([0, 1], [0], [0, 1])
        with self.assertRaises(ValueError):
            ascii_profile([0], [0], [0])
        with self.assertRaises(ValueError):
            ascii_profile([0, 1], [0, 0], [1, 1], width=4)
        with self.assertRaises(ValueError):
            ascii_profile([0, 1], [0, 0], [1, 1], height=2)


if __name__ == "__main__":
    unittest.main()
