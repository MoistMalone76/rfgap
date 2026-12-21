"""Tests for measurement-driven calibration."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from rfgap.calibration import (
    Calibration,
    fit_offset,
    fit_offset_slope,
    load_measurements,
)
from rfgap.diffraction import Profile
from rfgap.link import RadioLink, analyse_link


def write_csv(path: Path, rows) -> Path:
    lines = ["dist_km,loss_db"] + [f"{d},{r}" for d, r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class CalibrationTests(unittest.TestCase):
    def test_loss_is_offset_at_1km(self):
        c = Calibration(offset_db=3.0, slope_db_per_decade=2.0)
        self.assertAlmostEqual(c.loss_db(1.0), 3.0)
        self.assertAlmostEqual(c.loss_db(10.0), 5.0)
        self.assertAlmostEqual(c.loss_db(100.0), 7.0)

    def test_loss_validation(self):
        with self.assertRaises(ValueError):
            Calibration().loss_db(0.0)

    def test_round_trip(self):
        c = Calibration(offset_db=-1.5, slope_db_per_decade=0.25)
        with tempfile.TemporaryDirectory() as tmp:
            path = c.save(Path(tmp) / "cal.json")
            self.assertEqual(Calibration.load(path), c)

    def test_from_dict_defaults(self):
        self.assertEqual(Calibration.from_dict({}), Calibration())


class MeasurementTests(unittest.TestCase):
    def test_load_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_csv(Path(tmp) / "m.csv",
                             [(1.0, 2.0), (5.0, 1.0), (2.0, 3.5)])
            d, r = load_measurements(path)
        np.testing.assert_allclose(d, [1.0, 5.0, 2.0])
        np.testing.assert_allclose(r, [2.0, 1.0, 3.5])

    def test_empty_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.csv"
            path.write_text("dist_km,loss_db\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_measurements(path)

    def test_bad_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_measurements(path)

    def test_non_positive_distance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_csv(Path(tmp) / "m.csv", [(0.0, 1.0)])
            with self.assertRaises(ValueError):
                load_measurements(path)


class FitTests(unittest.TestCase):
    def test_offset_recovers_constant(self):
        r = np.full(9, 4.0)
        r[0] = 100.0  # outlier, the median ignores it
        c = fit_offset(np.linspace(1, 9, 9), r)
        self.assertAlmostEqual(c.offset_db, 4.0)
        self.assertEqual(c.slope_db_per_decade, 0.0)

    def test_offset_slope_recovers_line(self):
        d = np.array([1.0, 2.0, 5.0, 10.0, 20.0, 50.0])
        r = 2.0 + 3.0 * np.log10(d)
        c = fit_offset_slope(d, r)
        self.assertAlmostEqual(c.offset_db, 2.0, places=9)
        self.assertAlmostEqual(c.slope_db_per_decade, 3.0, places=9)

    def test_offset_slope_with_noise(self):
        rng = np.random.default_rng(7)
        d = np.logspace(0, 2, 40)
        r = -1.0 + 1.5 * np.log10(d) + rng.normal(0, 0.2, d.size)
        c = fit_offset_slope(d, r)
        self.assertAlmostEqual(c.offset_db, -1.0, delta=0.1)
        self.assertAlmostEqual(c.slope_db_per_decade, 1.5, delta=0.05)

    def test_fit_validation(self):
        with self.assertRaises(ValueError):
            fit_offset([1.0], [])
        with self.assertRaises(ValueError):
            fit_offset_slope([1.0], [2.0])
        with self.assertRaises(ValueError):
            fit_offset_slope([1.0, 2.0], [1.0])


class LinkIntegrationTests(unittest.TestCase):
    def test_calibration_adds_loss(self):
        link = RadioLink(id="c", name="c")
        p = Profile(np.zeros(101), 100.0, 30.0, 10.0, 300.0)
        base = analyse_link(p, link)
        cal = analyse_link(p, link, calibration_db=2.5)
        self.assertAlmostEqual(cal.total_loss_db, base.total_loss_db + 2.5)
        self.assertAlmostEqual(cal.margin_db, base.margin_db - 2.5)
        self.assertEqual(cal.calibration_db, 2.5)


if __name__ == "__main__":
    unittest.main()
