"""Tests for the P.2108 terrestrial clutter loss prototype."""
import unittest

from rfgap.clutter import (
    in_frequency_range,
    p2108_terrestrial_loss_db,
    p2109_entry_loss_db,
    q_inverse,
)


class QInverseTests(unittest.TestCase):
    def test_median(self):
        self.assertAlmostEqual(q_inverse(0.5), 0.0, places=12)

    def test_known_value(self):
        self.assertAlmostEqual(q_inverse(0.1), 1.28155, places=4)
        self.assertAlmostEqual(q_inverse(0.9), -1.28155, places=4)

    def test_validation(self):
        for p in (0.0, 1.0, -0.1, 1.5):
            with self.assertRaises(ValueError):
                q_inverse(p)


class ClutterLossTests(unittest.TestCase):
    # Hand-computed anchors from the P.2108-1 equations (f = 1 GHz):
    #   Ll = 25 dB, Ls(d=1 km) = 32.98 dB, sigma_cb ~= 4.061 dB
    def test_anchor_median_1km(self):
        self.assertAlmostEqual(
            p2108_terrestrial_loss_db(1.0, 1.0, 50.0), 24.95, places=1)

    def test_anchor_median_250m(self):
        self.assertAlmostEqual(
            p2108_terrestrial_loss_db(1.0, 0.25, 50.0), 18.48, places=1)

    def test_anchor_p90_1km(self):
        self.assertAlmostEqual(
            p2108_terrestrial_loss_db(1.0, 1.0, 90.0), 30.15, places=1)

    def test_percentage_ordering(self):
        lo = p2108_terrestrial_loss_db(1.0, 1.0, 10.0)
        mid = p2108_terrestrial_loss_db(1.0, 1.0, 50.0)
        hi = p2108_terrestrial_loss_db(1.0, 1.0, 90.0)
        self.assertLess(lo, mid)
        self.assertLess(mid, hi)

    def test_frequency_increases_loss(self):
        vals = [p2108_terrestrial_loss_db(f, 1.0, 50.0)
                for f in (0.5, 1.0, 2.0, 10.0)]
        self.assertEqual(vals, sorted(vals))

    def test_capped_at_2km(self):
        for p in (10.0, 50.0, 90.0):
            self.assertLessEqual(
                p2108_terrestrial_loss_db(1.0, 5.0, p),
                p2108_terrestrial_loss_db(1.0, 2.0, p) + 1e-9)

    def test_short_path_is_lower(self):
        self.assertLess(p2108_terrestrial_loss_db(1.0, 0.25, 50.0),
                        p2108_terrestrial_loss_db(1.0, 1.0, 50.0))

    def test_never_negative(self):
        for f in (0.5, 1.0, 10.0):
            for d in (0.25, 1.0, 10.0):
                self.assertGreaterEqual(p2108_terrestrial_loss_db(f, d), 0.0)

    def test_frequency_range_flag(self):
        self.assertTrue(in_frequency_range(1.0))
        self.assertFalse(in_frequency_range(0.127))  # VHF: extrapolation
        self.assertFalse(in_frequency_range(70.0))

    def test_validation(self):
        with self.assertRaises(ValueError):
            p2108_terrestrial_loss_db(0.0, 1.0)
        with self.assertRaises(ValueError):
            p2108_terrestrial_loss_db(1.0, 0.0)
        with self.assertRaises(ValueError):
            p2108_terrestrial_loss_db(1.0, 1.0, 0.0)


class BuildingEntryTests(unittest.TestCase):
    # Hand-computed from P.2109-2 at f = 1 GHz, P = 0.5, theta = 0:
    # traditional: A=12.64, B=9.1, C=-3 -> 14.31 dB
    # thermally efficient: A=28.19, B=27.8, C=-3 -> 31.01 dB
    def test_anchor_traditional(self):
        self.assertAlmostEqual(
            p2109_entry_loss_db(1.0, 0.5, 0.0, "traditional"), 14.31,
            places=2)

    def test_anchor_thermally_efficient(self):
        self.assertAlmostEqual(
            p2109_entry_loss_db(1.0, 0.5, 0.0, "thermally-efficient"), 31.01,
            places=2)

    def test_anchor_p90(self):
        # f = 1 GHz, p = 0.9: finv = 1.2816,
        # A = 12.64 + 1.2816*9.6, B = 9.1 + 1.2816*4.5, C = -3, then eq (1).
        self.assertAlmostEqual(p2109_entry_loss_db(1.0, 0.9), 25.356,
                               places=3)

    def test_anchor_p10(self):
        # f = 1 GHz, p = 0.1: finv = -1.2816, the lower tail of the mixture.
        self.assertAlmostEqual(p2109_entry_loss_db(1.0, 0.1), 5.724,
                               places=3)

    def test_thermally_efficient_is_higher(self):
        self.assertGreater(
            p2109_entry_loss_db(1.0, 0.5, 0.0, "thermally-efficient"),
            p2109_entry_loss_db(1.0, 0.5, 0.0, "traditional"))

    def test_probability_ordering(self):
        lo = p2109_entry_loss_db(1.0, 0.1)
        mid = p2109_entry_loss_db(1.0, 0.5)
        hi = p2109_entry_loss_db(1.0, 0.9)
        self.assertLess(lo, mid)
        self.assertLess(mid, hi)

    def test_elevation_increases_loss(self):
        self.assertGreater(p2109_entry_loss_db(1.0, 0.5, 30.0),
                           p2109_entry_loss_db(1.0, 0.5, 0.0))

    def test_frequency_increases_traditional_loss(self):
        self.assertGreater(p2109_entry_loss_db(10.0, 0.5),
                           p2109_entry_loss_db(1.0, 0.5))

    def test_validation(self):
        with self.assertRaises(ValueError):
            p2109_entry_loss_db(0.0)
        with self.assertRaises(ValueError):
            p2109_entry_loss_db(1.0, 0.0)
        with self.assertRaises(ValueError):
            p2109_entry_loss_db(1.0, 1.0)
        with self.assertRaises(ValueError):
            p2109_entry_loss_db(1.0, 0.5, building="castle")


if __name__ == "__main__":
    unittest.main()
