"""Tests for the diffraction prototype (ITU-R P.526 geometry)."""
import math
import unittest

import numpy as np

from rfgap.diffraction import (
    Profile,
    diffraction_loss_db,
    earth_bulge_m,
    fresnel_v,
    knife_edge_loss_db,
    wavelength_m,
)


def flat_profile(n=201, step_m=100.0, ground_m=0.0, tx_h=30.0, rx_h=10.0,
                 freq_mhz=300.0, k=None):
    z = np.full(n, ground_m)
    return Profile(z, step_m, ground_m + tx_h, ground_m + rx_h, freq_mhz, k)


def single_edge_profile(edge_m=100.0, n=201, step_m=100.0, tx_h=10.0,
                        rx_h=10.0, freq_mhz=300.0):
    z = np.zeros(n)
    z[n // 2] = edge_m
    return Profile(z, step_m, tx_h, rx_h, freq_mhz, k=None)


class KnifeEdgeTests(unittest.TestCase):
    def test_reference_values(self):
        # J(0) and J(1) are the standard P.526 curve anchors (~6 dB, ~13.9 dB).
        self.assertAlmostEqual(knife_edge_loss_db(0.0), 6.03, places=2)
        self.assertAlmostEqual(knife_edge_loss_db(1.0), 13.93, places=2)

    def test_no_loss_for_clearance(self):
        self.assertEqual(knife_edge_loss_db(-1.0), 0.0)
        self.assertAlmostEqual(knife_edge_loss_db(-0.78), 0.0, places=2)

    def test_matches_exact_fresnel_integral(self):
        # J(v) from the exact complex Fresnel integral (P.526 eq. 30)
        # versus our closed form (eq. 31, the ITU approximation).
        from scipy.special import fresnel
        for v in (-0.5, 0.0, 0.5, 1.0, 2.0, 4.0):
            s, c = fresnel(v)
            a, b = 0.5 - c, s - 0.5
            exact = -20.0 * math.log10(abs(0.5 * complex(a - b, a + b)))
            self.assertLess(abs(knife_edge_loss_db(v) - exact), 0.5,
                            f"v = {v}")

    def test_monotonic(self):
        vs = np.linspace(-2.0, 5.0, 50)
        losses = knife_edge_loss_db(vs)
        self.assertTrue(np.all(np.diff(losses) >= -1e-9))

    def test_array_matches_scalar(self):
        vs = np.array([-1.0, 0.0, 0.5, 2.0])
        arr = knife_edge_loss_db(vs)
        for v, a in zip(vs, arr):
            self.assertAlmostEqual(float(a), knife_edge_loss_db(float(v)))

    def test_invalid_frequency(self):
        with self.assertRaises(ValueError):
            wavelength_m(0.0)


class GeometryTests(unittest.TestCase):
    def test_earth_bulge_midpoint(self):
        # 10 km + 10 km at k = 4/3: 100 / (12.74 * 4/3) = 5.887 m
        self.assertAlmostEqual(float(earth_bulge_m(10_000, 10_000)), 5.887,
                               places=3)

    def test_fresnel_v_reference(self):
        # h = 10 m, d1 = d2 = 5 km, 300 MHz -> v = 10*sqrt(4/(lam*25000))
        lam = wavelength_m(300.0)
        expected = 10.0 * math.sqrt(2.0 * 10_000.0 / (lam * 5_000.0 * 5_000.0))
        self.assertAlmostEqual(float(fresnel_v(10.0, 5_000, 5_000, 300.0)),
                               expected, places=9)

    def test_fresnel_endpoint_is_not_an_obstacle(self):
        self.assertEqual(float(fresnel_v(50.0, 0.0, 5_000, 300.0)), -math.inf)

    def test_profile_validation(self):
        with self.assertRaises(ValueError):
            Profile(np.zeros(1), 100.0, 10.0, 10.0, 300.0)
        with self.assertRaises(ValueError):
            Profile(np.zeros(10), 0.0, 10.0, 10.0, 300.0)
        with self.assertRaises(ValueError):
            Profile(np.zeros(10), 100.0, 10.0, 10.0, 0.0)


class DiffractionTests(unittest.TestCase):
    def test_flat_path_has_no_loss(self):
        # Tall antennas: every point is well inside the first Fresnel zone.
        p = flat_profile(tx_h=100.0, rx_h=100.0)
        for method in ("deygout", "bullington"):
            self.assertEqual(diffraction_loss_db(p, method).excess_loss_db, 0.0)

    def test_grazing_path_is_bounded(self):
        # Low antennas on flat ground: partial Fresnel obstruction, but one
        # edge only - the loss must stay below the 6 dB at v = 0.
        p = flat_profile()
        res = diffraction_loss_db(p, "deygout")
        self.assertGreater(res.excess_loss_db, 0.0)
        self.assertLess(res.excess_loss_db, 6.0)
        self.assertEqual(len(res.edges), 1)

    def test_single_edge_matches_analytic(self):
        p = single_edge_profile(edge_m=100.0)
        d1 = d2 = (p.n - 1) / 2 * p.step_m
        v = float(fresnel_v(100.0 - 10.0, d1, d2, p.freq_mhz))
        expected = knife_edge_loss_db(v)
        self.assertGreater(expected, 0.0)
        dey = diffraction_loss_db(p, "deygout")
        bul = diffraction_loss_db(p, "bullington")
        self.assertAlmostEqual(dey.excess_loss_db, expected, places=6)
        self.assertAlmostEqual(bul.excess_loss_db, expected, places=6)
        self.assertEqual(len(dey.edges), 1)

    def test_two_edges_at_least_dominant_edge(self):
        z = np.zeros(301)
        z[100] = 100.0
        z[200] = 80.0
        p = Profile(z, 100.0, 10.0, 10.0, 300.0, k=None)
        v = p.v_array()
        dominant = knife_edge_loss_db(float(np.max(v)))
        dey = diffraction_loss_db(p, "deygout", max_edges=3)
        self.assertGreaterEqual(dey.excess_loss_db + 1e-9, dominant)
        self.assertLessEqual(len(dey.edges), 3)

    def test_max_edges_is_respected(self):
        z = np.zeros(401)
        for i, h in ((80, 60.0), (160, 80.0), (240, 70.0), (320, 50.0)):
            z[i] = h
        p = Profile(z, 100.0, 10.0, 10.0, 300.0, k=None)
        self.assertLessEqual(len(diffraction_loss_db(p, "deygout",
                                                    max_edges=2).edges), 2)

    def test_symmetry(self):
        z = np.array([0, 0, 80, 20, 120, 30, 0, 0], dtype=float)
        p1 = Profile(z, 500.0, 15.0, 5.0, 150.0, k=None)
        p2 = Profile(z[::-1], 500.0, 5.0, 15.0, 150.0, k=None)
        for method in ("deygout", "bullington"):
            self.assertAlmostEqual(
                diffraction_loss_db(p1, method).excess_loss_db,
                diffraction_loss_db(p2, method).excess_loss_db, places=6)

    def test_lower_frequency_diffracts_more(self):
        # Same geometry: VHF (100 MHz) has a wider Fresnel zone but a lower v
        # than UHF (400 MHz), so its knife-edge loss is smaller.
        p_vhf = single_edge_profile(freq_mhz=100.0)
        p_uhf = single_edge_profile(freq_mhz=400.0)
        self.assertLess(diffraction_loss_db(p_vhf).excess_loss_db,
                        diffraction_loss_db(p_uhf).excess_loss_db)

    def test_earth_curvature_adds_loss_on_long_path(self):
        # 50 km flat path, 30 m tx and 10 m rx: earth curvature pushes the
        # terrain into the path, so the loss must grow.
        flat = flat_profile(n=501, step_m=100.0, k=None)
        curved = flat_profile(n=501, step_m=100.0, k=4.0 / 3.0)
        loss_flat = diffraction_loss_db(flat).excess_loss_db
        loss_curved = diffraction_loss_db(curved).excess_loss_db
        self.assertGreater(loss_curved, loss_flat)

    def test_unknown_method(self):
        with self.assertRaises(ValueError):
            diffraction_loss_db(flat_profile(), "fresnel-kirchhoff")

    def test_two_edge_single_edge_matches_knife(self):
        p = single_edge_profile(edge_m=100.0)
        res = diffraction_loss_db(p, "two_edge")
        expected = knife_edge_loss_db(float(np.max(p.v_array())))
        self.assertAlmostEqual(res.excess_loss_db, expected, places=6)

    def test_two_edge_flat_is_zero(self):
        p = flat_profile(tx_h=100.0, rx_h=100.0)
        self.assertEqual(diffraction_loss_db(p, "two_edge").excess_loss_db, 0.0)

    def test_two_edge_symmetric(self):
        z = np.array([0, 0, 80, 20, 120, 30, 0, 0], dtype=float)
        p1 = Profile(z, 500.0, 15.0, 5.0, 150.0, k=None)
        p2 = Profile(z[::-1], 500.0, 5.0, 15.0, 150.0, k=None)
        self.assertAlmostEqual(
            diffraction_loss_db(p1, "two_edge").excess_loss_db,
            diffraction_loss_db(p2, "two_edge").excess_loss_db, places=6)

    def test_two_edge_at_least_the_components(self):
        z = np.zeros(301)
        z[100] = 100.0
        z[200] = 80.0
        p = Profile(z, 100.0, 10.0, 10.0, 300.0, k=None)
        res = diffraction_loss_db(p, "two_edge")
        self.assertEqual(len(res.edges), 2)
        self.assertGreaterEqual(res.excess_loss_db + 1e-9,
                                max(e.loss_db for e in res.edges))


if __name__ == "__main__":
    unittest.main()
