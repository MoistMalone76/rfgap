"""Tests for gap extraction (contiguous gap cells -> polygons)."""
import unittest

import numpy as np

from rfgap.coverage import CoverageResult
from rfgap.gaps import (
    _ring_area,
    gap_component_polygons,
    gap_components_to_geojson,
    gap_polygons,
    gap_runs,
    gaps_to_geojson,
    merge_runs,
)
from rfgap.surface import point_in_polygon


def make_result(rows=8, n_ranges=5, n_alts=2, threshold=0.0):
    margin = np.full((n_alts, rows, n_ranges), 50.0)
    return CoverageResult(
        lat=3.0, lon=101.0, tx_alt_m=60.0,
        azimuths_deg=np.arange(rows) * (360.0 / rows),
        ranges_km=np.arange(1, n_ranges + 1, dtype=float),
        altitudes_m=np.arange(n_alts, dtype=float) * 1000.0,
        margin_db=margin,
        status=np.zeros((n_alts, rows, n_ranges), dtype=np.uint8),
        gap_threshold_db=threshold,
    )


class RunTests(unittest.TestCase):
    def test_runs_per_row(self):
        mask = np.array([[1, 1, 0, 0, 1],
                         [0, 0, 0, 0, 0],
                         [1, 0, 1, 1, 0]], dtype=bool)
        runs = gap_runs(mask)
        self.assertEqual(len(runs), 4)
        self.assertEqual(runs[0], {"row": 0, "start": 0, "end": 1})
        self.assertEqual(runs[1], {"row": 0, "start": 4, "end": 4})
        self.assertEqual(runs[2], {"row": 2, "start": 0, "end": 0})
        self.assertEqual(runs[3], {"row": 2, "start": 2, "end": 3})

    def test_runs_empty(self):
        self.assertEqual(gap_runs(np.zeros((3, 4), dtype=bool)), [])

    def test_runs_validation(self):
        with self.assertRaises(ValueError):
            gap_runs(np.zeros(4))

    def test_merge_same_span_consecutive(self):
        runs = [{"row": 1, "start": 2, "end": 3},
                {"row": 2, "start": 2, "end": 3},
                {"row": 3, "start": 4, "end": 5},
                {"row": 5, "start": 2, "end": 3}]
        merged = merge_runs(runs)
        self.assertEqual(merged[0], {"row_start": 1, "row_end": 2,
                                     "start": 2, "end": 3})
        self.assertEqual(merged[1], {"row_start": 3, "row_end": 3,
                                     "start": 4, "end": 5})
        self.assertEqual(merged[2], {"row_start": 5, "row_end": 5,
                                     "start": 2, "end": 3})


class PolygonTests(unittest.TestCase):
    def test_single_run_polygon(self):
        res = make_result()
        res.margin_db[0, 2, 1:3] = -5.0  # az 90, ranges 2-3 km
        polys = gap_polygons(res, altitude_index=0)
        self.assertEqual(len(polys), 1)
        p = polys[0]
        self.assertEqual(p["altitude_m"], 0.0)
        self.assertAlmostEqual(p["azimuth_start_deg"], 67.5)
        self.assertAlmostEqual(p["azimuth_end_deg"], 112.5)
        self.assertAlmostEqual(p["range_start_km"], 1.5)
        self.assertAlmostEqual(p["range_end_km"], 3.5)
        ring = np.asarray(p["ring"])
        self.assertEqual(ring[0].tolist(), ring[-1].tolist())  # closed
        # cell centre is inside the ring
        lat = 3.0 + 2.5 * np.cos(np.radians(90)) / 111.19
        lon = 101.0 + 2.5 * np.sin(np.radians(90)) / (
            111.19 * np.cos(np.radians(3.0)))
        self.assertTrue(point_in_polygon(lon, lat, ring).all())

    def test_adjacent_rows_merge(self):
        res = make_result()
        res.margin_db[0, 2, 1:3] = -5.0
        res.margin_db[0, 3, 1:3] = -5.0
        self.assertEqual(len(gap_polygons(res, 0)), 1)

    def test_different_span_does_not_merge(self):
        res = make_result()
        res.margin_db[0, 2, 1] = -5.0
        res.margin_db[0, 3, 2] = -5.0
        self.assertEqual(len(gap_polygons(res, 0)), 2)

    def test_layers(self):
        res = make_result()
        res.margin_db[0, 0, 0] = -5.0
        res.margin_db[1, 1, 1] = -5.0
        self.assertEqual(len(gap_polygons(res, 0)), 1)
        self.assertEqual(len(gap_polygons(res, 1)), 1)
        both = gap_polygons(res)
        self.assertEqual(len(both), 2)
        self.assertEqual({p["altitude_m"] for p in both}, {0.0, 1000.0})

    def test_no_gaps(self):
        res = make_result()
        self.assertEqual(gap_polygons(res), [])
        js = gaps_to_geojson(res)
        self.assertEqual(js["type"], "FeatureCollection")
        self.assertEqual(js["features"], [])

    def test_nan_is_not_a_gap(self):
        res = make_result()
        res.margin_db[0, 0, 0] = np.nan
        self.assertEqual(gap_polygons(res, 0), [])

    def test_threshold(self):
        res = make_result(threshold=60.0)
        polys = gap_polygons(res, 0)
        self.assertEqual(len(polys), 1)  # all rows merge into one annulus
        p = polys[0]
        self.assertAlmostEqual(p["azimuth_end_deg"] - p["azimuth_start_deg"],
                               360.0)
        self.assertAlmostEqual(p["range_start_km"], 0.5)
        self.assertAlmostEqual(p["range_end_km"], 5.5)

    def test_geojson_shape(self):
        res = make_result()
        res.margin_db[0, 2, 1:3] = -5.0
        js = gaps_to_geojson(res, 0)
        self.assertEqual(len(js["features"]), 1)
        f = js["features"][0]
        self.assertEqual(f["geometry"]["type"], "Polygon")
        props = f["properties"]
        self.assertEqual(props["altitude_m"], 0.0)
        self.assertAlmostEqual(props["range_start_km"], 1.5)
        ring = f["geometry"]["coordinates"][0]
        self.assertGreaterEqual(len(ring), 4)
        self.assertEqual(ring[0], ring[-1])

    def test_azimuth_wrap(self):
        res = make_result()
        res.margin_db[0, 0, 0] = -5.0  # az 0 -> sector crosses north
        p = gap_polygons(res, 0)[0]
        self.assertLess(p["azimuth_start_deg"], 0.0)
        ring = np.asarray(p["ring"])
        self.assertTrue(np.isfinite(ring).all())


class ComponentTests(unittest.TestCase):
    def test_single_cell(self):
        res = make_result()
        res.margin_db[0, 2, 1] = -5.0
        polys = gap_component_polygons(res, 0)
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0]["cells"], 1)
        self.assertEqual(len(polys[0]["rings"]), 1)
        ring = np.asarray(polys[0]["rings"][0])
        self.assertEqual(ring[0].tolist(), ring[-1].tolist())
        self.assertEqual(len(ring), 5)  # quad + closing point
        # cell (row 2, range index 1) centre: az 90 deg, 2 km
        lat = 3.0
        lon = 101.0 + 2.0 / (111.19 * np.cos(np.radians(3.0)))
        self.assertTrue(point_in_polygon(lon, lat, ring).all())

    def test_adjacent_cells_merge(self):
        res = make_result()
        res.margin_db[0, 2, 1] = -5.0
        res.margin_db[0, 2, 2] = -5.0
        res.margin_db[0, 3, 1] = -5.0
        polys = gap_component_polygons(res, 0)
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0]["cells"], 3)

    def test_separate_cells(self):
        res = make_result()
        res.margin_db[0, 1, 1] = -5.0
        res.margin_db[0, 4, 3] = -5.0
        self.assertEqual(len(gap_component_polygons(res, 0)), 2)

    def test_azimuth_wrap_merges(self):
        res = make_result()
        res.margin_db[0, 0, 2] = -5.0
        res.margin_db[0, 7, 2] = -5.0  # row 7 touches row 0 across north
        polys = gap_component_polygons(res, 0)
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0]["cells"], 2)

    def test_hole_ring(self):
        res = make_result(rows=9, n_ranges=9)
        for i in range(3, 6):
            for j in range(3, 6):
                if i == 4 and j == 4:
                    continue  # the hole
                res.margin_db[0, i, j] = -5.0
        polys = gap_component_polygons(res, 0)
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0]["cells"], 8)
        self.assertEqual(len(polys[0]["rings"]), 2)  # outer + hole
        outer, hole = polys[0]["rings"]
        self.assertGreater(_ring_area(outer), _ring_area(hole))

    def test_nan_is_not_a_gap(self):
        res = make_result()
        res.margin_db[0, 0, 0] = np.nan
        self.assertEqual(gap_component_polygons(res, 0), [])

    def test_geojson_components(self):
        res = make_result()
        res.margin_db[0, 2, 1:3] = -5.0
        js = gap_components_to_geojson(res, 0)
        self.assertEqual(js["type"], "FeatureCollection")
        self.assertEqual(len(js["features"]), 1)
        f = js["features"][0]
        self.assertEqual(f["geometry"]["type"], "Polygon")
        self.assertEqual(f["properties"]["cells"], 2)
        ring = f["geometry"]["coordinates"][0]
        self.assertGreaterEqual(len(ring), 4)
        self.assertEqual(ring[0], ring[-1])


if __name__ == "__main__":
    unittest.main()