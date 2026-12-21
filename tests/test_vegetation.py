"""Tests for the P.833 woodland attenuation model."""
import math
import unittest

from rfgap.vegetation import Vegetation, woodland_defaults


class WoodlandDefaultsTests(unittest.TestCase):
    def test_table_values_are_exact(self):
        self.assertAlmostEqual(woodland_defaults(949.0)[0], 0.17)
        self.assertAlmostEqual(woodland_defaults(949.0)[1], 26.5)

    def test_clamped_outside(self):
        self.assertEqual(woodland_defaults(30.0), (0.04, 9.4))
        self.assertEqual(woodland_defaults(5000.0), (0.34, 34.1))

    def test_interpolation_is_between(self):
        g, a = woodland_defaults(600.0)
        self.assertTrue(0.12 < g < 0.17)
        self.assertTrue(18.0 < a < 26.5)

    def test_gamma_grows_with_frequency(self):
        vals = [woodland_defaults(f)[0] for f in (100, 300, 800, 1500, 2100)]
        self.assertEqual(vals, sorted(vals))

    def test_validation(self):
        with self.assertRaises(ValueError):
            woodland_defaults(0.0)


class VegetationLossTests(unittest.TestCase):
    def test_equation_1_hand_value(self):
        # A_m (1 - exp(-d gamma / A_m)) with 20 dB, 0.1 dB/m, 100 m
        v = Vegetation(depth_m=100.0, gamma_db_m=0.1, max_db=20.0)
        self.assertAlmostEqual(v.loss_db(300.0), 20.0 * (1 - math.exp(-0.5)),
                               places=9)

    def test_zero_depth(self):
        self.assertEqual(Vegetation(depth_m=0.0).loss_db(300.0), 0.0)

    def test_saturates_at_max(self):
        v = Vegetation(depth_m=100000.0, gamma_db_m=0.2, max_db=25.0)
        self.assertAlmostEqual(v.loss_db(300.0), 25.0, places=3)

    def test_monotonic_in_depth(self):
        vals = [Vegetation(depth_m=d).loss_db(900.0) for d in (10, 50, 200, 1000)]
        self.assertEqual(vals, sorted(vals))

    def test_defaults_follow_frequency(self):
        v = Vegetation(depth_m=100.0)
        self.assertLess(v.loss_db(100.0), v.loss_db(2000.0))

    def test_validation(self):
        with self.assertRaises(ValueError):
            Vegetation(depth_m=-1.0)
        with self.assertRaises(ValueError):
            Vegetation(depth_m=10.0, gamma_db_m=0.0)
        with self.assertRaises(ValueError):
            Vegetation(depth_m=10.0, max_db=0.0)


if __name__ == "__main__":
    unittest.main()
