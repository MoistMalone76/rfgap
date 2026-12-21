"""Tests for the NTIA legacy measurement parsers (small real-format fixtures)."""
import unittest

import numpy as np

from rfgap.ntia import (
    is_measurement,
    parse_data,
    parse_pars,
    parse_path,
    parse_pfl,
    pfl_name,
    resample_profile,
)

PARS = """\
Col.name      Freq      Pol       Rht       Xht       Xgn       Rgn       XdBm      MaxLb
A20          20.0840     V       1.3000    3.3000   -2.7000   -1.2000   54.0000  175.0000
A3H         101.5000     H       3.0000    3.1500    8.7000    -.8000   60.1000  194.0000
"""

PATH = """\
Path          Xlat      Xlon      Rlat      Rlon      Dist
MT-05-P13    40.0503 -105.2600   40.0250 -105.3100    5.1100
MT-20-P21    40.0503 -105.2600   39.8869 -105.3572   19.9500
"""

DATA = """\
Path       A20    A3H
---------  -----  -----
MT-05-P13   40.4   32.7
MT-20-P21   44.4
MT-30-P31   560.0  12.0
"""

PFL = """\
020MTP21.PFL     LAT       LON
TX CNTRY US     40.0503  254.7400
RX CNTRY US     39.8869  254.6428
First Point TX or RX: T
Tot. Path Length(km):       20.05
Number of Points:             3
----------------------------------
 -Distance-  Gnd Hgt
 fm first pt a.
      0.00     2300.
     10.00     2400.
     20.05     2350.
"""


class ParserTests(unittest.TestCase):
    def test_pars(self):
        pars = parse_pars(PARS)
        self.assertEqual(set(pars), {"A20", "A3H"})
        self.assertAlmostEqual(pars["A20"].frequency_mhz, 20.084)
        self.assertEqual(pars["A3H"].polarization, "H")
        self.assertAlmostEqual(pars["A20"].tx_height_m, 3.3)
        self.assertAlmostEqual(pars["A20"].max_basic_loss_db, 175.0)

    def test_pars_empty(self):
        with self.assertRaises(ValueError):
            parse_pars("")

    def test_path(self):
        paths = parse_path(PATH)
        self.assertEqual(set(paths), {"MT-05-P13", "MT-20-P21"})
        self.assertAlmostEqual(paths["MT-20-P21"].distance_km, 19.95)
        self.assertAlmostEqual(paths["MT-20-P21"].rx_lat, 39.8869)

    def test_data_fixed_width_and_blanks(self):
        data = parse_data(DATA)
        self.assertAlmostEqual(data["MT-05-P13"]["A20"], 40.4)
        self.assertAlmostEqual(data["MT-05-P13"]["A3H"], 32.7)
        self.assertIsNone(data["MT-20-P21"]["A3H"])  # blank column
        self.assertAlmostEqual(data["MT-30-P31"]["A20"], 560.0)

    def test_unobservable_values(self):
        data = parse_data(DATA)
        self.assertTrue(is_measurement(data["MT-05-P13"]["A20"]))
        self.assertFalse(is_measurement(data["MT-30-P31"]["A20"]))
        self.assertFalse(is_measurement(None))

    def test_pfl(self):
        p = parse_pfl(PFL)
        self.assertAlmostEqual(p.tx_lat, 40.0503)
        self.assertAlmostEqual(p.tx_lon, -105.26)  # 254.74 normalized
        self.assertAlmostEqual(p.rx_lon, -105.3572)
        self.assertTrue(p.tx_first)
        np.testing.assert_allclose(p.distances_km, [0.0, 10.0, 20.05])
        np.testing.assert_allclose(p.heights_m, [2300.0, 2400.0, 2350.0])

    def test_pfl_errors(self):
        with self.assertRaises(ValueError):
            parse_pfl("nothing useful")
        with self.assertRaises(ValueError):
            parse_pfl(PFL.replace("     20.05     2350.", "      5.00     2350."))

    def test_pfl_name(self):
        self.assertEqual(pfl_name("MT-20-P21"), "020mtp21.pfl")
        self.assertEqual(pfl_name("PL-05-P1"), "005plp01.pfl")
        with self.assertRaises(ValueError):
            pfl_name("nonsense")

    def test_resample(self):
        p = parse_pfl(PFL)
        z, step = resample_profile(p, step_m=100.0)
        self.assertEqual(step, 100.0)
        self.assertEqual(z.size, 201)  # 20.05 km at 100 m, floor + 1
        self.assertAlmostEqual(z[0], 2300.0)
        self.assertAlmostEqual(z[-1], np.interp(20000.0, [0, 10000, 20050],
                                                [2300, 2400, 2350]))

    def test_resample_reverses_when_rx_first(self):
        p = parse_pfl(PFL.replace("First Point TX or RX: T",
                                  "First Point TX or RX: R"))
        z, _ = resample_profile(p, step_m=1000.0)
        self.assertAlmostEqual(z[0], 2350.249, places=2)
        self.assertAlmostEqual(z[-1], 2300.0)


if __name__ == "__main__":
    unittest.main()
