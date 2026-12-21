"""Tests for the link budget: power, antennas, target height."""
import math
import unittest

import numpy as np

from rfgap.antenna import AntennaPattern
from rfgap.diffraction import Profile
from rfgap.hf import GroundConstants, MultiHopSkywave
from rfgap.vegetation import Vegetation
from rfgap.link import (
    RadioLink,
    Target,
    analyse_link,
    profile_for_target,
)


def make_link(**over) -> RadioLink:
    args = dict(id="t", name="test")
    args.update(over)
    return RadioLink(**args)


def ridge(n=201, step_m=100.0, peak_m=120.0):
    z = np.zeros(n)
    z[n // 2] = peak_m
    return z


class RadioLinkTests(unittest.TestCase):
    def test_fspl_reference(self):
        # 300 MHz at 1 km: 32.44 + 20 log10(300) = 81.98 dB
        self.assertAlmostEqual(make_link().fspl_db(1.0), 81.98, places=2)

    def test_power_scales_margin(self):
        a = make_link(tx_power_w=10.0)
        b = make_link(tx_power_w=20.0)  # +3.01 dB
        self.assertAlmostEqual(b.margin_db(10.0) - a.margin_db(10.0),
                               10.0 * math.log10(2.0), places=9)

    def test_tx_gain_scales_margin(self):
        a = make_link()
        b = make_link(tx_gain_dbi=a.tx_gain_dbi + 6.0)
        self.assertAlmostEqual(b.margin_db(10.0) - a.margin_db(10.0), 6.0)

    def test_rx_gain_scales_margin(self):
        a = make_link()
        b = make_link(rx_gain_dbi=a.rx_gain_dbi + 3.0)
        self.assertAlmostEqual(b.margin_db(10.0) - a.margin_db(10.0), 3.0)

    def test_excess_loss_reduces_margin(self):
        link = make_link()
        self.assertAlmostEqual(link.margin_db(10.0, excess_loss_db=7.5),
                               link.margin_db(10.0) - 7.5)

    def test_noise_floor_and_sensitivity(self):
        link = make_link(bandwidth_khz=25.0, noise_figure_db=5.0,
                         required_snr_db=10.0)
        self.assertAlmostEqual(link.noise_floor_dbm,
                               -174.0 + 10.0 * math.log10(25_000.0), places=9)
        self.assertAlmostEqual(link.sensitivity_dbm,
                               link.noise_floor_dbm + 15.0, places=9)

    def test_antenna_height_affects_profile(self):
        z = ridge()
        link = make_link(tx_height_m=5.0)
        tall = make_link(tx_height_m=150.0)
        target = Target("ground", 2.0)
        low = profile_for_target(z, 100.0, 0.0, link, target)
        high = profile_for_target(z, 100.0, 0.0, tall, target)
        self.assertGreater(
            analyse_link(low, link).diffraction_loss_db,
            analyse_link(high, tall).diffraction_loss_db)

    def test_eirp_uses_antenna_pattern_gain(self):
        panel = AntennaPattern("panel", gain_dbi=12.0, azimuth_deg=90.0)
        link = make_link(tx_power_w=10.0, tx_gain_dbi=0.0, tx_antenna=panel)
        self.assertAlmostEqual(link.eirp_dbm, link.tx_power_dbm + 12.0)

    def test_margin_uses_antenna_pattern_gain(self):
        panel = AntennaPattern("panel", gain_dbi=12.0, azimuth_deg=90.0)
        scalar = make_link(tx_gain_dbi=0.0)
        patterned = make_link(tx_gain_dbi=0.0, tx_antenna=panel)
        self.assertAlmostEqual(
            patterned.margin_db(10.0) - scalar.margin_db(10.0), 12.0,
            places=9)
        front = patterned.margin_db(10.0, azimuth_deg=90.0,
                                    elevation_deg=0.0)
        back = patterned.margin_db(10.0, azimuth_deg=270.0,
                                   elevation_deg=0.0)
        self.assertGreater(front, back)

    def test_max_range_uses_antenna_pattern_gain(self):
        panel = AntennaPattern("panel", gain_dbi=12.0, azimuth_deg=90.0)
        scalar = make_link(tx_gain_dbi=0.0)
        patterned = make_link(tx_gain_dbi=0.0, tx_antenna=panel)
        self.assertAlmostEqual(
            patterned.max_range_km() / scalar.max_range_km(),
            10.0 ** (12.0 / 20.0), places=6)
        self.assertAlmostEqual(patterned.margin_db(patterned.max_range_km()),
                               0.0, places=6)

    def test_max_range_is_positive_and_consistent(self):
        link = make_link()
        r = link.max_range_km()
        self.assertGreater(r, 0.0)
        self.assertAlmostEqual(link.margin_db(r), 0.0, places=6)

    def test_status_thresholds(self):
        link = make_link(solid_margin_db=10.0)
        self.assertEqual(link.status(10.0), "solid")
        self.assertEqual(link.status(0.0), "marginal")
        self.assertEqual(link.status(-0.1), "no_link")

    def test_validation(self):
        with self.assertRaises(ValueError):
            make_link(frequency_mhz=0.0)
        with self.assertRaises(ValueError):
            make_link(tx_power_w=0.0)
        with self.assertRaises(ValueError):
            make_link(tx_height_m=-1.0)


    def test_vegetation_adds_loss(self):
        link = make_link()
        p = Profile(np.zeros(101), 100.0, 30.0, 10.0, 900.0)
        base = analyse_link(p, link)
        wooded = analyse_link(p, link, vegetation=Vegetation(depth_m=100.0))
        self.assertGreater(wooded.vegetation_loss_db, 0.0)
        self.assertAlmostEqual(wooded.total_loss_db,
                               base.total_loss_db + wooded.vegetation_loss_db,
                               places=9)
        self.assertLess(wooded.margin_db, base.margin_db)


    def test_cross_polarization_reduces_margin(self):
        p = Profile(np.zeros(101), 100.0, 30.0, 10.0, 300.0)
        matched = RadioLink(id="p", name="p",
                            tx_antenna=AntennaPattern("isotropic", polarization="vertical"),
                            rx_antenna=AntennaPattern("isotropic", polarization="vertical"))
        crossed = RadioLink(id="p", name="p",
                            tx_antenna=AntennaPattern("isotropic", polarization="vertical"),
                            rx_antenna=AntennaPattern("isotropic", polarization="horizontal"))
        good = analyse_link(p, matched, azimuth_deg=90.0, elevation_deg=0.0)
        bad = analyse_link(p, crossed, azimuth_deg=90.0, elevation_deg=0.0)
        self.assertAlmostEqual(good.margin_db - bad.margin_db, 20.0)


class TargetTests(unittest.TestCase):
    def test_kind_validation(self):
        with self.assertRaises(ValueError):
            Target("ship", 10.0)

    def test_height_validation(self):
        with self.assertRaises(ValueError):
            Target("air", -1.0)

    def test_ground_target_profile(self):
        z = ridge()
        link = make_link(tx_height_m=15.0)
        p = profile_for_target(z, 100.0, 50.0, link, Target("ground", 2.0))
        self.assertAlmostEqual(p.tx_alt_m, 65.0)
        self.assertAlmostEqual(p.rx_alt_m, 2.0)

    def test_air_target_profile(self):
        z = ridge()
        link = make_link(tx_height_m=15.0)
        p = profile_for_target(z, 100.0, 50.0, link, Target("air", 3000.0))
        self.assertAlmostEqual(p.rx_alt_m, 3000.0)

    def test_air_target_sees_over_ridge(self):
        z = ridge(peak_m=120.0)
        link = make_link(tx_height_m=15.0)
        ground = profile_for_target(z, 100.0, 0.0, link, Target("ground", 2.0))
        air = profile_for_target(z, 100.0, 0.0, link, Target("air", 3000.0))
        ground_loss = analyse_link(ground, link).diffraction_loss_db
        air_loss = analyse_link(air, link).diffraction_loss_db
        self.assertGreater(ground_loss, 0.0)
        self.assertEqual(air_loss, 0.0)

    def test_analyse_link_composes_losses(self):
        z = ridge()
        link = make_link()
        p = profile_for_target(z, 100.0, 0.0, link, Target("ground", 2.0))
        res = analyse_link(p, link)
        self.assertAlmostEqual(res.total_loss_db,
                               res.fspl_db + res.diffraction_loss_db, places=9)
        self.assertAlmostEqual(res.margin_db,
                               link.margin_db(res.distance_km,
                                              res.diffraction_loss_db), places=9)

    def test_bel_adds_loss(self):
        z = ridge()
        link = make_link()
        p = profile_for_target(z, 100.0, 0.0, link, Target("ground", 2.0))
        base = analyse_link(p, link)
        indoor = analyse_link(p, link, bel_p=0.5)
        self.assertGreater(indoor.bel_loss_db, 0.0)
        self.assertAlmostEqual(indoor.total_loss_db,
                               base.total_loss_db + indoor.bel_loss_db,
                               places=9)
        self.assertLess(indoor.margin_db, base.margin_db)

    def test_groundwave_adds_loss_in_hf(self):
        z = ridge()
        link = make_link(frequency_mhz=7.0)
        p = profile_for_target(z, 100.0, 0.0, link, Target("ground", 2.0))
        base = analyse_link(p, link)
        hf = analyse_link(p, link, groundwave=GroundConstants())
        self.assertGreater(hf.groundwave_loss_db, 0.0)
        self.assertAlmostEqual(hf.total_loss_db,
                               base.total_loss_db + hf.groundwave_loss_db,
                               places=9)
        self.assertLess(hf.margin_db, base.margin_db)

    def test_skywave_path_excludes_terrain_diffraction(self):
        # 200 km path: beyond the 172 km skip distance of the prior.  The
        # skywave ray leaves the terrain behind, so the P.526 loss is
        # reported but not summed.
        link = make_link(frequency_mhz=7.0)
        p = Profile(np.zeros(2001), 100.0, 15.0, 2.0, 7.0)
        res = analyse_link(p, link, skywave=MultiHopSkywave())
        self.assertIsNotNone(res.skywave_loss_db)
        self.assertGreater(res.diffraction_loss_db, 0.0)
        self.assertFalse(res.diffraction_in_total)
        self.assertAlmostEqual(res.total_loss_db,
                               res.fspl_db + res.skywave_loss_db, places=9)

    def test_groundwave_keeps_terrain_diffraction(self):
        link = make_link(frequency_mhz=7.0)
        p = Profile(np.zeros(2001), 100.0, 15.0, 2.0, 7.0)
        res = analyse_link(p, link, groundwave=GroundConstants())
        self.assertTrue(res.diffraction_in_total)
        self.assertAlmostEqual(res.total_loss_db,
                               res.fspl_db + res.diffraction_loss_db
                               + res.groundwave_loss_db, places=9)

    def test_groundwave_and_skywave_use_better_path_not_sum(self):
        link = make_link(frequency_mhz=7.0)
        p = Profile(np.zeros(2001), 100.0, 15.0, 2.0, 7.0)
        both = analyse_link(p, link, groundwave=GroundConstants(),
                            skywave=MultiHopSkywave())
        self.assertIsNotNone(both.skywave_loss_db)
        used_sky = both.skywave_loss_db <= both.groundwave_loss_db
        self.assertEqual(both.diffraction_in_total, not used_sky)
        self.assertAlmostEqual(
            both.total_loss_db,
            both.fspl_db + min(both.groundwave_loss_db, both.skywave_loss_db)
            + (0.0 if used_sky else both.diffraction_loss_db), places=9)

    def test_groundwave_outside_hf_band_is_skipped(self):
        link = make_link(frequency_mhz=127.0)
        p = Profile(np.zeros(101), 100.0, 30.0, 10.0, 127.0)
        res = analyse_link(p, link, groundwave=GroundConstants())
        self.assertEqual(res.groundwave_loss_db, 0.0)
        self.assertTrue(res.diffraction_in_total)

    def test_skywave_skip_zone_leaves_loss_unchanged(self):
        z = ridge()  # 20 km, inside the skip zone
        link = make_link(frequency_mhz=7.0)
        p = profile_for_target(z, 100.0, 0.0, link, Target("ground", 2.0))
        base = analyse_link(p, link)
        skip = analyse_link(p, link, skywave=MultiHopSkywave())
        self.assertIsNone(skip.skywave_loss_db)
        self.assertAlmostEqual(skip.total_loss_db, base.total_loss_db)

    def test_analyse_link_profile_validation(self):
        with self.assertRaises(ValueError):
            profile_for_target(np.zeros(1), 100.0, 0.0, make_link(),
                               Target())


if __name__ == "__main__":
    unittest.main()
