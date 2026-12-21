"""Tests for antenna patterns."""
import unittest

import numpy as np

from rfgap.antenna import AntennaPattern, polarization_mismatch_db


class IsotropicTests(unittest.TestCase):
    def test_constant(self):
        a = AntennaPattern("isotropic", gain_dbi=3.0)
        self.assertAlmostEqual(a.gain(0.0, 0.0), 3.0)
        self.assertAlmostEqual(a.gain(123.0, 80.0), 3.0)

    def test_array_input(self):
        a = AntennaPattern("isotropic", gain_dbi=1.0)
        out = a.gain(np.array([0.0, 90.0]), np.array([0.0, 10.0]))
        np.testing.assert_allclose(out, [1.0, 1.0])


class MonopoleTests(unittest.TestCase):
    def test_horizon_is_max(self):
        a = AntennaPattern("monopole", gain_dbi=2.0)
        self.assertAlmostEqual(a.gain(0.0, 0.0), 2.0, places=6)

    def test_zenith_is_floored(self):
        a = AntennaPattern("monopole", gain_dbi=2.0)
        self.assertAlmostEqual(a.gain(0.0, 90.0), 2.0 + a.floor_db, places=6)

    def test_azimuth_symmetry(self):
        a = AntennaPattern("monopole", gain_dbi=0.0)
        self.assertAlmostEqual(a.gain(10.0, 30.0), a.gain(200.0, 30.0))


class PanelTests(unittest.TestCase):
    def make(self):
        return AntennaPattern("panel", gain_dbi=12.0, azimuth_deg=90.0,
                              h_beamwidth_deg=60.0, v_beamwidth_deg=10.0,
                              front_to_back_db=25.0)

    def test_boresight_is_max(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(90.0, 0.0), 12.0)

    def test_half_power_azimuth(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(120.0, 0.0), 9.0, places=6)
        self.assertAlmostEqual(a.gain(60.0, 0.0), 9.0, places=6)

    def test_half_power_elevation(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(90.0, 5.0), 9.0, places=6)

    def test_behind_is_front_to_back(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(270.0, 0.0), 12.0 - 25.0, places=6)

    def test_azimuth_wraps(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(90.0 + 360.0, 0.0), a.gain(90.0, 0.0))

    def test_validation(self):
        with self.assertRaises(ValueError):
            AntennaPattern("panel", h_beamwidth_deg=0.0)
        with self.assertRaises(ValueError):
            AntennaPattern("yagi")


class DipoleTests(unittest.TestCase):
    def test_vertical_horizon_is_max(self):
        a = AntennaPattern("dipole", orientation="vertical")
        self.assertAlmostEqual(a.gain(0.0, 0.0), 2.15, places=6)

    def test_vertical_zenith_is_floored(self):
        a = AntennaPattern("dipole", orientation="vertical")
        self.assertAlmostEqual(a.gain(0.0, 90.0), a.floor_db, places=6)

    def test_horizontal_broadside_is_max(self):
        a = AntennaPattern("dipole", orientation="horizontal", azimuth_deg=0.0)
        self.assertAlmostEqual(a.gain(90.0, 0.0), 2.15, places=6)
        self.assertAlmostEqual(a.gain(270.0, 0.0), 2.15, places=6)

    def test_horizontal_along_axis_is_floored(self):
        a = AntennaPattern("dipole", orientation="horizontal", azimuth_deg=0.0)
        self.assertAlmostEqual(a.gain(0.0, 0.0), a.floor_db, places=6)

    def test_orientation_validation(self):
        with self.assertRaises(ValueError):
            AntennaPattern("dipole", orientation="slant")


class NvisLobeTests(unittest.TestCase):
    def test_low_horizontal_dipole_peaks_overhead(self):
        a = AntennaPattern("dipole", orientation="horizontal",
                           frequency_mhz=7.0, ground_height_m=10.0)
        self.assertGreater(a.gain(0.0, 90.0), a.gain(0.0, 5.0))

    def test_horizontal_is_null_at_horizon(self):
        a = AntennaPattern("dipole", orientation="horizontal",
                           frequency_mhz=7.0, ground_height_m=10.0)
        self.assertAlmostEqual(a.gain(0.0, 0.0), a.floor_db, places=6)

    def test_vertical_dipole_peaks_at_horizon(self):
        a = AntennaPattern("dipole", orientation="vertical",
                           frequency_mhz=7.0, ground_height_m=10.0)
        self.assertGreater(a.gain(0.0, 0.0), a.gain(0.0, 90.0))

    def test_higher_antenna_lowers_the_first_lobe(self):
        def peak(h):
            a = AntennaPattern("dipole", orientation="horizontal",
                               frequency_mhz=7.0, ground_height_m=h)
            els = np.arange(0, 91, 1.0)
            gains = [a.gain(0.0, float(e)) for e in els]
            return els[int(np.argmax(gains))]

        self.assertGreater(peak(10.0), peak(60.0))

    def test_free_space_without_frequency(self):
        a = AntennaPattern("dipole", orientation="horizontal")
        self.assertAlmostEqual(a.gain(90.0, 0.0), 2.15, places=6)

    def test_validation(self):
        with self.assertRaises(ValueError):
            AntennaPattern("dipole", frequency_mhz=0.0)
        with self.assertRaises(ValueError):
            AntennaPattern("dipole", ground_height_m=-1.0)


class PolarizationTests(unittest.TestCase):
    def test_matching(self):
        self.assertEqual(polarization_mismatch_db("vertical", "vertical"), 0.0)
        self.assertEqual(polarization_mismatch_db("rhcp", "rhcp"), 0.0)

    def test_orthogonal_linear(self):
        self.assertEqual(polarization_mismatch_db("vertical", "horizontal"), 20.0)

    def test_opposite_circular(self):
        self.assertEqual(polarization_mismatch_db("rhcp", "lhcp"), 20.0)

    def test_circular_to_linear(self):
        self.assertEqual(polarization_mismatch_db("rhcp", "vertical"), 3.0)
        self.assertEqual(polarization_mismatch_db("horizontal", "lhcp"), 3.0)

    def test_custom_cross_pol_loss(self):
        self.assertEqual(
            polarization_mismatch_db("vertical", "horizontal", 12.0), 12.0)

    def test_validation(self):
        with self.assertRaises(ValueError):
            polarization_mismatch_db("diagonal", "vertical")
        with self.assertRaises(ValueError):
            polarization_mismatch_db("vertical", "horizontal", -1.0)
        with self.assertRaises(ValueError):
            AntennaPattern("isotropic", polarization="diagonal")


class CustomTests(unittest.TestCase):
    def make(self):
        grid = np.array([[0.0, 4.0], [8.0, 12.0]])  # az 0/180, el -90/90
        return AntennaPattern("custom", grid=grid,
                              grid_azimuths_deg=np.array([0.0, 180.0]),
                              grid_elevations_deg=np.array([-90.0, 90.0]))

    def test_corners(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(0.0, -90.0), 0.0)
        self.assertAlmostEqual(a.gain(0.0, 90.0), 4.0)
        self.assertAlmostEqual(a.gain(180.0, -90.0), 8.0)
        self.assertAlmostEqual(a.gain(180.0, 90.0), 12.0)

    def test_centre_is_bilinear(self):
        self.assertAlmostEqual(self.make().gain(90.0, 0.0), 6.0)

    def test_azimuth_wraps(self):
        a = self.make()
        self.assertAlmostEqual(a.gain(350.0, 0.0), a.gain(-10.0, 0.0))

    def test_matches_naive_bilinear_reference(self):
        rng = np.random.default_rng(7)
        grid = rng.uniform(-10.0, 10.0, size=(5, 4))
        azs = np.array([0.0, 40.0, 130.0, 200.0, 330.0])
        els = np.array([-90.0, -30.0, 20.0, 90.0])
        a = AntennaPattern("custom", grid=grid, grid_azimuths_deg=azs,
                           grid_elevations_deg=els)

        def reference(az, el):
            az_ext = np.append(azs, azs[0] + 360.0)
            g_ext = np.vstack([grid, grid[:1]])
            elq = np.clip(el, els[0], els[-1])
            by_el = np.array([np.interp(elq, els, g_ext[i])
                              for i in range(g_ext.shape[0])])
            return float(np.interp(az % 360.0, az_ext, by_el))

        for az in (0.0, 20.0, 350.0, 359.9, -10.0):
            for el in (-90.0, -12.0, 0.0, 55.0, 90.0):
                self.assertAlmostEqual(a.gain(az, el), reference(az, el),
                                       places=12)

    def test_array_matches_scalar(self):
        a = self.make()
        az = np.array([0.0, 90.0, 350.0])
        el = np.array([0.0, 10.0, -20.0])
        out = a.gain(az, el)
        for z, e, o in zip(az, el, out):
            self.assertAlmostEqual(a.gain(float(z), float(e)), float(o))

    def test_validation(self):
        with self.assertRaises(ValueError):
            AntennaPattern("custom")
        with self.assertRaises(ValueError):
            AntennaPattern("custom", grid=np.zeros(3),
                           grid_azimuths_deg=np.array([0.0]),
                           grid_elevations_deg=np.array([0.0]))
        with self.assertRaises(ValueError):
            AntennaPattern("custom", grid=np.zeros((2, 2)),
                           grid_azimuths_deg=np.array([10.0, 5.0]),
                           grid_elevations_deg=np.array([-90.0, 90.0]))


if __name__ == "__main__":
    unittest.main()
