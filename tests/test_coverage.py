"""Tests for the azimuth x range x altitude coverage grid."""
import unittest

import numpy as np

from rfgap.antenna import AntennaPattern
from rfgap.coverage import build_coverage
from rfgap.geo import haversine_km
from rfgap.link import RadioLink
from rfgap.surface import HeightRaster


class FlatGround:
    def elevation(self, lat, lon):
        return 0.0

    def elevations(self, lats, lons):
        return np.zeros(np.broadcast(lats, lons).shape)


class RingRidge:
    """A 150 m ridge at a fixed distance from the origin."""

    def __init__(self, lat, lon, ridge_m=150.0, at_km=3.0, half_width_km=0.2):
        self.lat, self.lon = lat, lon
        self.ridge_m = ridge_m
        self.at_km = at_km
        self.half_width_km = half_width_km

    def elevation(self, lat, lon):
        d = haversine_km(self.lat, self.lon, lat, lon)
        return self.ridge_m if abs(d - self.at_km) <= self.half_width_km else 0.0

    def elevations(self, lats, lons):
        la, lo = np.broadcast_arrays(np.asarray(lats, float),
                                    np.asarray(lons, float))
        out = np.empty(la.shape)
        for idx in np.ndindex(la.shape):
            out[idx] = self.elevation(la[idx], lo[idx])
        return out


def make_link(**over):
    args = dict(id="g", name="grid", frequency_mhz=127.0,
                tx_power_w=25.0, tx_height_m=30.0)
    args.update(over)
    return RadioLink(**args)


def run(ground, link=None, **over):
    args = dict(max_range_km=5.0, azimuth_step_deg=45.0,
                range_step_km=1.0, altitudes_m=(2.0, 3000.0),
                dem_step_m=120.0)
    args.update(over)
    return build_coverage(3.139, 101.687, link or make_link(), ground, **args)


class FlatCoverageTests(unittest.TestCase):
    def test_shapes_and_axes(self):
        res = run(FlatGround())
        self.assertEqual(res.margin_db.shape, (2, 8, 5))
        self.assertEqual(res.status.shape, (2, 8, 5))
        np.testing.assert_allclose(res.azimuths_deg, np.arange(0, 360, 45))
        np.testing.assert_allclose(res.ranges_km, [1, 2, 3, 4, 5])
        np.testing.assert_allclose(res.altitudes_m, [2.0, 3000.0])

    def test_flat_ground_is_fully_covered(self):
        res = run(FlatGround())
        self.assertTrue(res.assessed.all())
        for row in res.gap_fraction():
            self.assertEqual(row["gap_fraction"], 0.0)
            self.assertEqual(row["covered_fraction"], 1.0)

    def test_high_threshold_makes_everything_a_gap(self):
        res = run(FlatGround(), gap_threshold_db=1000.0)
        for row in res.gap_fraction():
            self.assertEqual(row["gap_fraction"], 1.0)

    def test_sector_summary(self):
        res = run(FlatGround())
        rows = res.sector_summary(0)
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["sector"], "N")
        for row in rows:
            self.assertEqual(row["gap_fraction"], 0.0)

    def test_to_dict_round_trip(self):
        d = run(FlatGround()).to_dict()
        self.assertEqual(d["base"]["lat"], 3.139)
        self.assertEqual(len(d["altitudes_m"]), 2)
        self.assertEqual(len(d["gap_fraction"]), 2)


class RidgeTests(unittest.TestCase):
    def test_ridge_shadows_ground_but_not_air(self):
        ground = RingRidge(3.139, 101.687)
        # 60 dB threshold: the strong VHF link stays positive everywhere,
        # but the ridge drops the ground margin below the threshold.
        res = run(ground, gap_threshold_db=60.0)
        ground_row, air_row = res.gap_fraction()
        self.assertGreater(ground_row["gap_fraction"], 0.0)
        self.assertLess(ground_row["gap_fraction"], 1.0)  # near ranges still ok
        self.assertEqual(air_row["gap_fraction"], 0.0)

    def test_buildings_reduce_ground_margin(self):
        ground = FlatGround()
        bare = run(ground)
        raster = HeightRaster(101.0, 3.0, 102.0, 4.0,
                              np.full((50, 50), 40.0))
        urban = run(ground, buildings=raster)
        self.assertLessEqual(np.nanmean(urban.margin_db[0]),
                             np.nanmean(bare.margin_db[0]))
        self.assertAlmostEqual(np.nanmean(urban.margin_db[1]),
                               np.nanmean(bare.margin_db[1]), places=6)

    def test_ground_target_altitude_is_above_terrain_not_roof(self):
        ground = FlatGround()
        bare = run(ground)
        raster = HeightRaster(101.0, 3.0, 102.0, 4.0,
                              np.full((50, 50), 10.0))
        urban = run(ground, buildings=raster)
        # At 2 m AGL the target sits above the terrain, not above the roof,
        # so the building surface reduces the margin.
        self.assertLess(urban.margin_db[0, 0, 0],
                        bare.margin_db[0, 0, 0] - 1.0)

    def test_antenna_pattern_changes_margins_by_bearing(self):
        panel = AntennaPattern("panel", gain_dbi=12.0, azimuth_deg=90.0,
                               h_beamwidth_deg=60.0, v_beamwidth_deg=20.0,
                               front_to_back_db=25.0)
        res = run(FlatGround(), link=make_link(tx_antenna=panel))
        az = list(res.azimuths_deg)
        east = res.margin_db[0, az.index(90.0), -1]
        west = res.margin_db[0, az.index(270.0), -1]
        self.assertGreater(east, west)


class EdgeGround:
    """Flat ground with no DEM data from sample 25 (3.0 km) outwards."""

    def elevation(self, lat, lon):
        return 0.0

    def elevations(self, lats, lons):
        la, _ = np.broadcast_arrays(np.asarray(lats, float),
                                    np.asarray(lons, float))
        out = np.zeros(la.shape)
        out[..., 25:] = np.nan
        return out


class DemEdgeTests(unittest.TestCase):
    def test_range_at_first_missing_sample_is_not_assessed(self):
        res = run(EdgeGround())
        # 3.0 km is the first range without DEM data: must not be assessed.
        self.assertTrue(np.isnan(res.margin_db[:, :, 2]).all())
        # 2.0 km is inside the DEM coverage: must be assessed.
        self.assertFalse(np.isnan(res.margin_db[:, :, 1]).any())


class ValidationTests(unittest.TestCase):
    def test_no_dem_at_base(self):
        class Empty:
            def elevation(self, lat, lon):
                return None

        with self.assertRaises(ValueError):
            run(Empty())

    def test_bad_steps(self):
        with self.assertRaises(ValueError):
            run(FlatGround(), azimuth_step_deg=0.0)
        with self.assertRaises(ValueError):
            run(FlatGround(), range_step_km=0.0)
        with self.assertRaises(ValueError):
            run(FlatGround(), dem_step_m=0.0)

    def test_bad_altitudes(self):
        with self.assertRaises(ValueError):
            run(FlatGround(), altitudes_m=())
        with self.assertRaises(ValueError):
            run(FlatGround(), altitudes_m=(-1.0,))

    def test_range_step_larger_than_range(self):
        with self.assertRaises(ValueError):
            run(FlatGround(), max_range_km=0.5, range_step_km=1.0)



if __name__ == "__main__":
    unittest.main()
