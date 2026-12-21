"""Tests for the HF layer: ground-wave attenuation and skywave interface."""
import math
import unittest

from rfgap.hf import (
    GroundConstants,
    NoSkywave,
    MultiHopSkywave,
    SkywaveState,
    complex_permittivity,
    effective_earth_radius_km,
    flat_earth_field_factor,
    frequency_plan,
    fresnel_attenuation,
    groundwave_constants,
    groundwave_excess_loss_db,
    long_range_km,
    numerical_distance,
    skywave_loss_db,
    surface_impedance,
    best_frequency,
)

SEA = GroundConstants(conductivity_s_m=5.0, relative_permittivity=80.0)
LAND = GroundConstants()


class GroundWaveTests(unittest.TestCase):
    def test_perfect_conductor_has_little_excess_loss(self):
        sea = GroundConstants(conductivity_s_m=1e9, relative_permittivity=80.0)
        # Curvature still costs a little on a 30 km path, but far less than land.
        self.assertLess(groundwave_excess_loss_db(7.0, 1.0, sea), 0.1)
        long_sea = groundwave_excess_loss_db(7.0, 30.0, sea)
        self.assertLess(long_sea, 1.0)
        self.assertLess(long_sea, groundwave_excess_loss_db(7.0, 30.0, LAND))

    def test_average_ground_loses_more_than_sea(self):
        self.assertGreater(groundwave_excess_loss_db(7.0, 50.0, LAND),
                           groundwave_excess_loss_db(7.0, 50.0, SEA))

    def test_loss_increases_with_distance(self):
        vals = [groundwave_excess_loss_db(7.0, d) for d in (10.0, 30.0, 80.0)]
        self.assertEqual(vals, sorted(vals))
        self.assertGreater(vals[-1], vals[0])

    def test_lower_frequency_reaches_further(self):
        low = groundwave_excess_loss_db(3.0, 50.0)
        high = groundwave_excess_loss_db(15.0, 50.0)
        self.assertLess(low, high)

    def test_poorer_ground_loses_more(self):
        good = GroundConstants(conductivity_s_m=0.03)
        poor = GroundConstants(conductivity_s_m=0.001)
        self.assertGreater(groundwave_excess_loss_db(7.0, 40.0, poor),
                           groundwave_excess_loss_db(7.0, 40.0, good))

    def test_seawater_field_is_near_free_space(self):
        self.assertGreater(flat_earth_field_factor(7.0, 30.0, SEA), 0.8)

    def test_fresnel_attenuation_between_zero_and_one(self):
        for d in (1.0, 10.0, 50.0, 200.0):
            f = fresnel_attenuation(numerical_distance(7.0, d, LAND))
            self.assertGreater(f, 0.0)
            self.assertLessEqual(f, 1.0 + 1e-9)

    def test_far_field_asymptote(self):
        # |F| ~ 1/(2|p|) for |p| >> 1
        p = complex(20.0, 5.0)
        self.assertAlmostEqual(fresnel_attenuation(p),
                               abs(1.0 / (2.0 * p)), places=2)

    def test_complex_permittivity(self):
        eps = complex_permittivity(7.0, GroundConstants(0.005, 15.0))
        f_hz = 7e6
        self.assertAlmostEqual(eps.real, 15.0)
        self.assertAlmostEqual(
            eps.imag, -0.005 / (8.8541878128e-12 * 2 * math.pi * f_hz))

    def test_numerical_distance_positive_real_part(self):
        p = numerical_distance(7.0, 30.0, LAND)
        self.assertGreater(p.real, 0.0)

    def test_surface_impedance_polarizations(self):
        v = surface_impedance(7.0, LAND, "vertical")
        h = surface_impedance(7.0, LAND, "horizontal")
        self.assertLess(abs(v), abs(h))  # vertical sees the smaller impedance
        with self.assertRaises(ValueError):
            surface_impedance(7.0, LAND, "circular")

    def test_effective_earth_radius_standard_atmosphere(self):
        a_e = effective_earth_radius_km(301.0)
        self.assertAlmostEqual(a_e, 6371.0088 * 4.0 / 3.0, places=0)

    def test_height_terms_are_symmetric(self):
        a = flat_earth_field_factor(1.0, 20.0, LAND, h_tx_m=10.0, h_rx_m=2.0)
        b = flat_earth_field_factor(1.0, 20.0, LAND, h_tx_m=2.0, h_rx_m=10.0)
        self.assertAlmostEqual(a, b, places=12)

    def test_height_changes_the_field(self):
        low = flat_earth_field_factor(1.0, 20.0, LAND)
        high = flat_earth_field_factor(1.0, 20.0, LAND, h_tx_m=10.0)
        self.assertGreater(abs(high - low), 1e-3)

    def test_matches_ntia_lfmf_flat_earth_reference(self):
        # Reference values from NTIA/LFMF 1.1 (ITU-R P.368), vertical,
        # 2 m antennas, 1000 W: basic loss minus free-space loss.
        cases = [
            (3.0, 30.0, LAND, 35.08),
            (7.0, 10.0, LAND, 37.33),
            (7.0, 30.0, LAND, 47.67),
            (15.0, 10.0, LAND, 45.71),
            (7.0, 30.0, SEA, 1.09),
        ]
        for freq, dist, ground, expected in cases:
            got = groundwave_excess_loss_db(freq, dist, ground,
                                            h_tx_m=2.0, h_rx_m=2.0)
            self.assertAlmostEqual(got, expected, delta=0.05,
                                   msg=f"{freq} MHz, {dist} km")

    def test_groundwave_constants_frequency_guard(self):
        self.assertIsNotNone(groundwave_constants(7.0))
        self.assertIsNone(groundwave_constants(127.0))
        self.assertIsNone(groundwave_constants(30.1))

    def test_long_range_switch(self):
        # 80 * 7^(-1/3) ~= 41.8 km
        self.assertAlmostEqual(long_range_km(7.0), 41.78, places=1)

    def test_validation(self):
        with self.assertRaises(ValueError):
            GroundConstants(conductivity_s_m=-1.0)
        with self.assertRaises(ValueError):
            GroundConstants(relative_permittivity=0.5)
        with self.assertRaises(ValueError):
            groundwave_excess_loss_db(0.0, 10.0)
        with self.assertRaises(ValueError):
            groundwave_excess_loss_db(31.0, 10.0)  # outside 0.01-30 MHz
        with self.assertRaises(ValueError):
            groundwave_excess_loss_db(7.0, 0.0)
        with self.assertRaises(ValueError):
            fresnel_attenuation(complex(-1.0, 0.0))
        with self.assertRaises(ValueError):
            effective_earth_radius_km(100.0)


class MultiHopSkywaveTests(unittest.TestCase):
    def model(self, **over):
        args = dict(absorption_7mhz_db_1000km=10.0)
        args.update(over)
        return MultiHopSkywave(**args)

    def state(self, hour=12.0, ssn=100.0, month=6):
        return SkywaveState(time_utc_hour=hour, month=month,
                            sunspot_number=ssn)

    def test_skip_distance(self):
        # 2 * 300 / tan(74 deg) = 172 km
        self.assertAlmostEqual(self.model().skip_min_km(), 172.0, places=0)
        self.assertIsNone(self.model().excess_loss_db(
            frequency_mhz=7.0, distance_km=100.0, elevation_deg=20.0,
            state=self.state()))

    def test_takeoff_and_muf(self):
        m = self.model()
        best = m.diagnose(frequency_mhz=7.0, distance_km=400.0,
                          state=self.state())
        self.assertEqual(best["hops"], 1)
        self.assertAlmostEqual(best["takeoff_deg"], 56.31, places=1)
        # MUF = foF2(day, SSN 100) / sin(56.31) = 13.0 / 0.832
        self.assertAlmostEqual(best["muf_mhz"], 15.62, places=2)

    def test_above_muf_returns_none(self):
        # 18 MHz is above the MUF of every hop that is not too steep
        self.assertIsNone(self.model().excess_loss_db(
            frequency_mhz=18.0, distance_km=400.0, elevation_deg=10.0,
            state=self.state()))
        self.assertIsNotNone(self.model().excess_loss_db(
            frequency_mhz=7.0, distance_km=400.0, elevation_deg=10.0,
            state=self.state()))

    def test_excess_loss_value(self):
        # d = 400 km, absorption_7mhz_db_1000km=10.0: spreading 5.12 dB,
        # absorption 7.21 dB, plus the 8.7 dB P.533 excess term
        got = self.model().excess_loss_db(
            frequency_mhz=7.0, distance_km=400.0, elevation_deg=10.0,
            state=self.state())
        self.assertAlmostEqual(got, 21.03, places=1)

    def test_more_hops_on_long_paths(self):
        # 5000 km cannot be one hop (max_hop_km 4000): two 2500 km hops
        best = self.model().diagnose(frequency_mhz=7.0, distance_km=5000.0,
                                     state=self.state())
        self.assertEqual(best["hops"], 2)

    def test_ground_reflections_add_loss(self):
        m = self.model()
        best = m.diagnose(frequency_mhz=7.0, distance_km=5000.0,
                          state=self.state())
        hop = 2500.0
        path = 2 * math.hypot(hop, 600.0)
        expected = (20 * math.log10(path / 5000.0)
                    + 10.0 * path / 1000.0 * (7 / 7) ** 2
                    + 2.0 + 8.7)
        self.assertAlmostEqual(best["loss_db"], expected, places=9)

    def test_night_absorbs_less(self):
        day = self.model().excess_loss_db(frequency_mhz=5.0, distance_km=400.0,
                                          elevation_deg=10.0,
                                          state=self.state(hour=12.0))
        night = self.model().excess_loss_db(frequency_mhz=5.0, distance_km=400.0,
                                            elevation_deg=10.0,
                                            state=self.state(hour=22.0))
        self.assertLess(night, day)

    def test_higher_frequency_absorbs_less(self):
        m = self.model(fo_f2_day_mhz=30.0)
        low = m.excess_loss_db(frequency_mhz=7.0, distance_km=400.0,
                               elevation_deg=10.0, state=self.state())
        high = m.excess_loss_db(frequency_mhz=14.0, distance_km=400.0,
                                elevation_deg=10.0, state=self.state())
        self.assertLess(high, low)

    def test_spreading_shrinks_with_distance(self):
        m = self.model(absorption_7mhz_db_1000km=0.0, fo_f2_day_mhz=30.0)
        near = m.excess_loss_db(frequency_mhz=7.0, distance_km=300.0,
                                elevation_deg=10.0, state=self.state())
        far = m.excess_loss_db(frequency_mhz=7.0, distance_km=3000.0,
                               elevation_deg=10.0, state=self.state())
        self.assertLess(far, near)

    def test_sunspot_raises_fof2(self):
        m = self.model()
        self.assertGreater(m.fo_f2_mhz(self.state(ssn=200.0)),
                           m.fo_f2_mhz(self.state(ssn=0.0)))

    def test_month_changes_fof2_and_muf(self):
        m = self.model()
        june = self.state(month=6)
        march = self.state(month=3)
        self.assertAlmostEqual(m.seasonal_factor(june), 1.0)
        self.assertAlmostEqual(m.seasonal_factor(march), 1.08)
        self.assertGreater(m.fo_f2_mhz(march), m.fo_f2_mhz(june))
        self.assertGreater(m.muf_mhz(400.0, march), m.muf_mhz(400.0, june))
        self.assertIsNotNone(m.diagnose(frequency_mhz=16.0, distance_km=400.0,
                                        state=march))
        self.assertIsNone(m.diagnose(frequency_mhz=16.0, distance_km=400.0,
                                     state=june))

    def test_month_and_sunspot_change_absorption(self):
        m = self.model()
        kw = dict(frequency_mhz=7.0, distance_km=400.0, elevation_deg=10.0)
        self.assertAlmostEqual(m.absorption_factor(self.state()), 1.0)
        june = m.excess_loss_db(**kw, state=self.state(month=6))
        march = m.excess_loss_db(**kw, state=self.state(month=3))
        low = m.excess_loss_db(**kw, state=self.state(ssn=0.0))
        high = m.excess_loss_db(**kw, state=self.state(ssn=300.0))
        self.assertNotAlmostEqual(june, march, places=2)
        self.assertLess(march, june)  # equinox absorbs less than June
        self.assertLess(low, high)  # more sunspots absorb more

    def test_validation(self):
        with self.assertRaises(ValueError):
            MultiHopSkywave(virtual_height_km=0.0)
        with self.assertRaises(ValueError):
            MultiHopSkywave(fo_f2_day_mhz=0.0)
        with self.assertRaises(ValueError):
            MultiHopSkywave(max_elevation_deg=0.0)
        with self.assertRaises(ValueError):
            MultiHopSkywave(max_hops=0)
        with self.assertRaises(ValueError):
            self.model().excess_loss_db(frequency_mhz=0.0, distance_km=400.0,
                                        elevation_deg=10.0,
                                        state=self.state())


class SkywaveReferenceTests(unittest.TestCase):
    """Reference checks pinning MUF and absorption to known values."""

    def model(self, **over):
        args = dict()
        args.update(over)
        return MultiHopSkywave(**args)

    def state(self, hour=12.0, ssn=100.0, month=6):
        return SkywaveState(time_utc_hour=hour, month=month,
                            sunspot_number=ssn)

    def test_fof2_reference(self):
        m = self.model()
        # day, SSN 100, June: foF2 = 10 + (10-4)*1.0 ... wait day_factor 1.0
        # base day 10, night 4; day_factor 1.0 -> 4 + (10-4)*1 = 10
        # seasonal 1.0, sunspot 1+0.003*100 = 1.3 -> 13.0
        self.assertAlmostEqual(m.fo_f2_mhz(self.state()), 13.0, places=2)

    def test_muf_reference(self):
        m = self.model()
        # 400 km one hop: theta = atan2(600, 400) = 56.31 deg
        # MUF = 13.0 / sin(56.31) = 15.62 MHz
        self.assertAlmostEqual(m.muf_mhz(400.0, self.state()), 15.62,
                               places=2)

    def test_absorption_reference(self):
        # 400 km, 7 MHz, noon, SSN 100, default model (19 dB/1000km + 8.7)
        got = self.model().excess_loss_db(
            frequency_mhz=7.0, distance_km=400.0, elevation_deg=10.0,
            state=self.state())
        self.assertAlmostEqual(got, 27.52, places=1)

    def test_night_absorbs_less_reference(self):
        m = self.model()
        day = m.excess_loss_db(frequency_mhz=5.0, distance_km=400.0,
                               elevation_deg=10.0,
                               state=self.state(hour=12.0))
        night = m.excess_loss_db(frequency_mhz=5.0, distance_km=400.0,
                                 elevation_deg=10.0,
                                 state=self.state(hour=22.0))
        self.assertLess(night, day)


class FrequencyPlanTests(unittest.TestCase):
    def model(self, **over):
        return MultiHopSkywave(**over)

    def state(self, hour=12.0, ssn=100.0):
        return SkywaveState(time_utc_hour=hour, sunspot_number=ssn)

    def test_muf_inside_skip_zone_is_none(self):
        self.assertIsNone(self.model().muf_mhz(100.0, self.state()))
        self.assertIsNone(self.model().fot_mhz(100.0, self.state()))

    def test_muf_rises_with_distance(self):
        # lower take-off angle at longer range -> higher MUF (secant law)
        m = self.model()
        near = m.muf_mhz(300.0, self.state())
        far = m.muf_mhz(3000.0, self.state())
        self.assertGreater(far, near)

    def test_fot_is_85_percent_of_muf(self):
        m = self.model()
        self.assertAlmostEqual(m.fot_mhz(1000.0, self.state()),
                               0.85 * m.muf_mhz(1000.0, self.state()))

    def test_plan_default_sweep(self):
        rows = frequency_plan(self.model(), distance_km=1000.0,
                              state=self.state())
        self.assertEqual(len(rows), 57)  # 2-30 MHz in 0.5 MHz steps
        self.assertEqual(rows[0]["frequency_mhz"], 2.0)
        self.assertTrue(any(r["excess_loss_db"] is None for r in rows))

    def test_best_frequency_is_the_minimum(self):
        best = best_frequency(self.model(), distance_km=1000.0,
                              state=self.state())
        self.assertIsNotNone(best)
        rows = frequency_plan(self.model(), distance_km=1000.0,
                              state=self.state())
        usable = [r["excess_loss_db"] for r in rows
                  if r["excess_loss_db"] is not None]
        self.assertAlmostEqual(best["excess_loss_db"], min(usable))

    def test_best_frequency_in_skip_zone(self):
        self.assertIsNone(best_frequency(self.model(), distance_km=50.0,
                                        state=self.state()))

    def test_night_prefers_lower_frequencies(self):
        m = self.model()
        day = best_frequency(m, distance_km=1000.0, state=self.state(hour=12.0))
        night = best_frequency(m, distance_km=1000.0, state=self.state(hour=22.0))
        self.assertLessEqual(night["frequency_mhz"], day["frequency_mhz"])


class ResidueSeriesTests(unittest.TestCase):
    """P.368 residue series vs NTIA LFMF reference values (long paths)."""

    def test_residue_matches_ntia_lfmf(self):
        cases = [
            (7.0, 100.0, GroundConstants(conductivity_s_m=0.005,
                                         relative_permittivity=15.0), 2.0, 62.460),
            (7.0, 200.0, GroundConstants(conductivity_s_m=0.005,
                                         relative_permittivity=15.0), 2.0, 77.950),
            (7.0, 500.0, GroundConstants(conductivity_s_m=0.005,
                                         relative_permittivity=15.0), 2.0, 125.618),
            (3.0, 200.0, GroundConstants(conductivity_s_m=0.005,
                                         relative_permittivity=15.0), 2.0, 60.571),
            (15.0, 200.0, GroundConstants(conductivity_s_m=0.005,
                                           relative_permittivity=15.0), 2.0, 93.054),
            (7.0, 100.0, GroundConstants(conductivity_s_m=5.0,
                                         relative_permittivity=80.0), 2.0, 4.433),
        ]
        for freq, dist, ground, h, expected in cases:
            got = groundwave_excess_loss_db(freq, dist, ground,
                                            h_tx_m=h, h_rx_m=h)
            self.assertAlmostEqual(got, expected, delta=0.05,
                                   msg=f"{freq} MHz, {dist} km")

    def test_residue_switch_distance(self):
        # beyond 80*f^(-1/3) km the residue branch is used
        self.assertLess(long_range_km(7.0), 100.0)
        # 100 km > switch -> residue; compare to NTIA already above
        g = GroundConstants(conductivity_s_m=0.005,
                            relative_permittivity=15.0)
        got = groundwave_excess_loss_db(7.0, 100.0, g, h_tx_m=2.0,
                                        h_rx_m=2.0)
        self.assertGreater(got, 60.0)


class SkywaveInterfaceTests(unittest.TestCase):
    def test_default_model_says_nothing(self):
        self.assertIsNone(
            skywave_loss_db(NoSkywave(), frequency_mhz=7.0,
                            distance_km=100.0, elevation_deg=5.0))

    def test_state_validation(self):
        with self.assertRaises(ValueError):
            SkywaveState(time_utc_hour=24.0)
        with self.assertRaises(ValueError):
            SkywaveState(month=13)
        with self.assertRaises(ValueError):
            SkywaveState(sunspot_number=-1.0)

    def test_fake_model_is_used(self):
        class FlatSkywave:
            name = "flat"

            def excess_loss_db(self, *, frequency_mhz, distance_km,
                               elevation_deg, state):
                return 10.0 + distance_km / 100.0

        self.assertAlmostEqual(
            skywave_loss_db(FlatSkywave(), frequency_mhz=7.0,
                            distance_km=200.0, elevation_deg=10.0), 12.0)


if __name__ == "__main__":
    unittest.main()
