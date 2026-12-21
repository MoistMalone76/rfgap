"""Tests for the CCIR foF2 map loader (synthetic files in the archive format)."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from rfgap.ionosphere import (
    blend_ssn,
    gyrofrequency_mhz,
    load_fof2_maps,
    load_ikim,
    magnetic_dip,
    magnetic_field,
    time_harmonics,
    versy_g,
    versy_gamma,
    virtim_ab,
)


def _fof2_file(values: np.ndarray) -> str:
    """Write a fake fof2CCIR.asc: title, then 12 month blocks, 6 values/line."""
    lines = ["        CCIR foF2 test file"]
    for month in range(1, 13):
        lines.append(f"      {month}")
        flat = values[month - 1].flatten(order="F")
        for k in range(0, flat.size, 6):
            lines.append("".join(f"{v:15.8E}" for v in flat[k:k + 6]))
    return "\n".join(lines) + "\n"


def _coeff_file(ikim: np.ndarray) -> str:
    lines = ["     1", "         IKIM"]
    flat = ikim.flatten(order="F")
    for k in range(0, flat.size, 10):
        lines.append("".join(f"{int(v):5d}" for v in flat[k:k + 10]))
    lines.append("         DUD")
    return "\n".join(lines) + "\n"


class Fof2MapTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        self.maps = rng.uniform(1, 15, size=(12, 13, 76, 2))
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "fof2CCIR.asc"
        self.path.write_text(_fof2_file(self.maps), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip(self):
        got = load_fof2_maps(self.path)
        self.assertEqual(got.shape, (12, 13, 76, 2))
        np.testing.assert_allclose(got, self.maps, rtol=1e-6)

    def test_ssn_blending(self):
        low = blend_ssn(self.maps, 3, 0.0)
        high = blend_ssn(self.maps, 3, 100.0)
        mid = blend_ssn(self.maps, 3, 50.0)
        np.testing.assert_allclose(low, self.maps[2, :, :, 0])
        np.testing.assert_allclose(high, self.maps[2, :, :, 1])
        np.testing.assert_allclose(mid, 0.5 * (low + high))

    def test_blend_validation(self):
        with self.assertRaises(ValueError):
            blend_ssn(self.maps, 0, 50.0)
        with self.assertRaises(ValueError):
            blend_ssn(np.zeros((12, 3, 3, 2)), 1, 50.0)

    def test_truncated_month_is_rejected(self):
        text = self.path.read_text(encoding="utf-8")
        cut = text.rsplit("\n", 400)[0]
        self.path.write_text(cut, encoding="utf-8")
        with self.assertRaises(ValueError):
            load_fof2_maps(self.path)


class IkimTests(unittest.TestCase):
    def test_round_trip(self):
        ikim = np.arange(60).reshape(10, 6)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "coeff01.asc"
            path.write_text(_coeff_file(ikim), encoding="utf-8")
            np.testing.assert_array_equal(load_ikim(path), ikim)

    def test_missing_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "coeff01.asc"
            path.write_text("nothing here\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_ikim(path)


class VersyTests(unittest.TestCase):
    def ikim(self):
        t = np.zeros((10, 6), dtype=int)
        t[0, 3] = 4   # K = 4 for iz = 4
        t[8, 3] = 7   # n_terms = 8
        return t

    def test_g_terms(self):
        g = versy_g(self.ikim(), clat=0.5, clong=1.0, gmdip=0.3, iz=4,
                    n_terms=8)
        sx = np.sin(0.3)
        self.assertAlmostEqual(g[0], 1.0)
        self.assertAlmostEqual(g[1], sx)
        self.assertAlmostEqual(g[2], sx ** 2)
        self.assertAlmostEqual(g[4], sx ** 4)
        self.assertAlmostEqual(g[5], np.cos(0.5) * np.cos(1.0))
        self.assertAlmostEqual(g[6], np.cos(0.5) * np.sin(1.0))

    def test_equal_lo_kk_continues_the_series(self):
        # Regression from the reference comparison: when LO == KK the
        # Fortran still runs the continuation loop.
        k = self.ikim()
        k[0, 3] = 4          # K = 4 -> KK = 8 at jg = 1
        k[1, 3] = 8          # LO == KK
        g = versy_g(k, 0.5, 1.0, 0.3, 4, 9)
        cx = np.cos(0.5)
        self.assertAlmostEqual(g[5], cx * np.cos(1.0), places=12)   # G(6)
        self.assertAlmostEqual(g[7], np.sin(0.3) * cx * np.cos(1.0),
                               places=12)                          # G(8)

    def test_e_layer_uses_latitude(self):
        g = versy_g(self.ikim(), clat=0.5, clong=1.0, gmdip=0.3, iz=6,
                    n_terms=8)
        self.assertAlmostEqual(g[1], np.sin(0.5))

    def test_longitude_is_periodic(self):
        a = versy_g(self.ikim(), 0.5, 1.0, 0.3, 4, 8)
        b = versy_g(self.ikim(), 0.5, 1.0 + 2 * np.pi, 0.3, 4, 8)
        np.testing.assert_allclose(a, b, atol=1e-9)

    def test_gamma_is_the_dot_product(self):
        ab = np.arange(1, 298, dtype=float)
        gamma = versy_gamma(self.ikim(), ab, 0.5, 1.0, 0.3, 4)
        g = versy_g(self.ikim(), 0.5, 1.0, 0.3, 4, 8)
        base = 171  # IC(4) - 1
        self.assertAlmostEqual(gamma, float(np.dot(ab[base:base + 8], g)))

    def test_validation(self):
        with self.assertRaises(ValueError):
            versy_g(np.zeros((3, 3), int), 0, 0, 0, 4, 8)
        with self.assertRaises(ValueError):
            versy_g(self.ikim(), 0, 0, 0, 7, 8)
        with self.assertRaises(ValueError):
            versy_g(self.ikim(), 0, 0, 0, 4, 0)
        with self.assertRaises(ValueError):
            versy_gamma(self.ikim(), np.zeros(100), 0, 0, 0, 4)


class VirtimTests(unittest.TestCase):
    def ikim(self, n_time=0, n_geo=1):
        k = np.zeros((10, 6), dtype=int)
        k[9, :] = n_time
        k[8, :] = n_geo - 1
        return k

    def test_noon_harmonics(self):
        c, s = time_harmonics(12.0)
        np.testing.assert_allclose(c, 1.0)
        np.testing.assert_allclose(s, 0.0, atol=1e-12)

    def test_midnight_harmonics(self):
        c, s = time_harmonics(0.0)
        for jb in range(8):
            self.assertAlmostEqual(c[jb], (-1.0) ** (jb + 1))
            self.assertAlmostEqual(s[jb], 0.0, places=12)

    def test_angle_addition(self):
        c, s = time_harmonics(7.3)
        t = np.radians(15 * 7.3 - 180)
        for jb in range(8):
            self.assertAlmostEqual(complex(c[jb], s[jb]),
                                   np.exp(1j * (jb + 1) * t), places=10)

    def test_validation(self):
        with self.assertRaises(ValueError):
            time_harmonics(24.0)
        with self.assertRaises(ValueError):
            time_harmonics(1.0, 0)

    def test_virtim_no_time_variation(self):
        cofion = np.arange(1, 2605, dtype=float)
        ab = virtim_ab(cofion, self.ikim(), 12.0)
        offsets = (1, 276, 703, 978, 1966, 2407)
        for iz, off in enumerate(offsets):
            self.assertAlmostEqual(ab[(1, 56, 117, 172, 248, 297)[iz] - 1],
                                   cofion[off - 1])

    def test_virtim_one_harmonic(self):
        cofion = np.zeros(2604)
        off = 978  # F2 block
        cofion[off - 1] = 5.0        # base
        cofion[off] = 2.0            # S1 term
        cofion[off + 1] = 3.0        # C1 term
        ab = virtim_ab(cofion, self.ikim(n_time=1), 6.0)
        c, s = time_harmonics(6.0)
        self.assertAlmostEqual(ab[171], 5.0 + 2.0 * s[0] + 3.0 * c[0])

    def test_virtim_validation(self):
        with self.assertRaises(ValueError):
            virtim_ab(np.zeros(10), self.ikim(), 12.0)
        with self.assertRaises(ValueError):
            virtim_ab(np.zeros(2604), np.zeros((3, 3), int), 12.0)


class MagneticTests(unittest.TestCase):
    def test_dip_is_bounded(self):
        for lat in np.radians([-80, -30, 0, 30, 80]):
            d = magnetic_dip(lat, 1.0)
            self.assertLessEqual(abs(d), np.pi / 2)

    def test_dip_sign_flips_between_hemispheres(self):
        north = magnetic_dip(np.radians(40), np.radians(100))
        south = magnetic_dip(np.radians(-40), np.radians(100))
        self.assertGreater(north, 0.0)
        self.assertLess(south, 0.0)

    def test_dip_is_small_near_the_equator(self):
        self.assertLess(abs(magnetic_dip(0.0, np.radians(101))), 0.6)

    def test_dip_steep_at_the_poles(self):
        self.assertGreater(magnetic_dip(1.56905124, 0.0), 1.2)

    def test_height_effect_is_small(self):
        a = magnetic_dip(np.radians(3), np.radians(101), height_m=0.0)
        b = magnetic_dip(np.radians(3), np.radians(101), height_m=300000.0)
        self.assertLess(abs(a - b), 0.2)

    def test_gyrofrequency_is_plausible(self):
        gf = gyrofrequency_mhz(np.radians(3), np.radians(101))
        self.assertGreater(gf, 0.5)
        self.assertLess(gf, 3.0)

    def test_reference_pins(self):
        # Regression pins of the port (the voacapl cross-check is recorded
        # in PLAN.md 4.2g; it is not reproduced by the suite).
        self.assertAlmostEqual(
            magnetic_dip(np.radians(3.0), np.radians(101.0)),
            -0.2571427136595393, places=9)
        self.assertAlmostEqual(
            gyrofrequency_mhz(np.radians(3.0), np.radians(101.0)),
            0.9927429038613422, places=9)
        self.assertAlmostEqual(
            magnetic_dip(np.radians(40.0), np.radians(100.0)),
            0.8577727967568284, places=9)

    def test_field_vector_is_finite(self):
        for lat in np.radians([-89, -45, 0, 45, 89]):
            up, north, east = magnetic_field(lat, 0.5)
            self.assertTrue(np.isfinite([up, north, east]).all())


if __name__ == "__main__":
    unittest.main()
