"""Tests for the HTML/SVG coverage report."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from rfgap.coverage import CoverageResult
from rfgap.report import (
    _gap_table,
    coverage_report_html,
    coverage_svg,
    margin_color,
    write_coverage_report,
)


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
        notes=["planning-grade <b>DEM</b>"],
    )


class MarginColorTests(unittest.TestCase):
    def test_buckets(self):
        self.assertEqual(margin_color(-1.0, 0.0), "#f5a623")
        self.assertEqual(margin_color(5.0, 0.0), "#ffd166")
        self.assertEqual(margin_color(20.0, 0.0), "#46c46b")
        self.assertEqual(margin_color(None, 0.0), "#3a3f4a")
        self.assertEqual(margin_color(float("nan"), 0.0), "#3a3f4a")

    def test_threshold_shifts_buckets(self):
        self.assertEqual(margin_color(15.0, 10.0), "#ffd166")


class SvgTests(unittest.TestCase):
    def test_one_path_per_assessed_cell(self):
        res = make_result()
        svg = coverage_svg(res, 0)
        self.assertEqual(svg.count("<path"), 8 * 5)
        self.assertIn("<svg", svg)
        for label in ("N", "E", "S", "W"):
            self.assertIn(f">{label}</text>", svg)

    def test_nan_cells_are_skipped(self):
        res = make_result()
        res.margin_db[0, 0, 0] = np.nan
        self.assertEqual(coverage_svg(res, 0).count("<path"), 8 * 5 - 1)

    def test_altitude_index_changes_text(self):
        res = make_result()
        self.assertIn("1000 m layer", coverage_svg(res, 1))

    def test_validation(self):
        res = make_result()
        with self.assertRaises(ValueError):
            coverage_svg(res, 5)
        with self.assertRaises(ValueError):
            coverage_svg(res, 0, size=50)


class HtmlTests(unittest.TestCase):
    def test_report_contains_sections(self):
        res = make_result()
        doc = coverage_report_html(res, title="KL test")
        self.assertTrue(doc.startswith("<!doctype html>"))
        self.assertIn("KL test", doc)
        self.assertIn("Sectors at 0 m", doc)
        self.assertIn("Gap GeoJSON", doc)
        self.assertIn("1000 m layer", doc)
        self.assertEqual(doc.count("<svg"), 2)  # one per altitude layer

    def test_empty_layer_shows_dash_not_nan(self):
        res = make_result()
        res.margin_db[0] = np.nan
        table = _gap_table(res)
        self.assertNotIn("nan", table.lower())
        self.assertIn("<td>-", table)

    def test_notes_are_escaped(self):
        res = make_result()
        doc = coverage_report_html(res)
        self.assertIn("planning-grade &lt;b&gt;DEM&lt;/b&gt;", doc)
        self.assertNotIn("<b>DEM</b>", doc)

    def test_meta_overrides(self):
        res = make_result()
        doc = coverage_report_html(res, meta={"band": "VHF 127 MHz"})
        self.assertIn("VHF 127 MHz", doc)

    def test_write_report(self):
        res = make_result()
        with tempfile.TemporaryDirectory() as tmp:
            path = write_coverage_report(res, Path(tmp) / "sub" / "r.html")
            self.assertTrue(path.is_file())
            self.assertIn("rfgap coverage report",
                          path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
