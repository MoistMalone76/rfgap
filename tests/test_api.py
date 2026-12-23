"""Tests for the rfgap FastAPI service."""
import json
import os
import unittest
from unittest import mock

import numpy as np
from fastapi.testclient import TestClient

from rfgap.api import server
from rfgap.api.server import app
from rfgap.coverage import CoverageResult
from rfgap.dem import Ground

HAS_DEM = Ground().has_cover(3.139, 101.687)


class FlatGround:
    available = True
    dir = "fake"
    tiles = []

    def has_cover(self, lat, lon):
        return True

    def elevation(self, lat, lon):
        return 0.0

    def elevations(self, lats, lons):
        return np.zeros(np.broadcast(lats, lons).shape)


class MissingEndGround(FlatGround):
    """DEM covers the start only; the end of the path has no tile."""

    def elevations(self, lats, lons):
        out = np.zeros(np.broadcast(lats, lons).shape)
        out[..., -1] = np.nan
        return out

LINK = {
    "lat": 3.139, "lon": 101.687,
    "frequency_mhz": 127.0, "power_w": 25.0, "tx_height_m": 15.0,
    "tx_gain_dbi": 2.0, "rx_gain_dbi": 2.0, "antenna": "omni",
    "use_buildings": False, "groundwave": False,
}


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        # the app's lifespan closes the DEM handles under uvicorn; the
        # TestClient does not run it, so close them here (open rasterio
        # datasets otherwise raise at interpreter shutdown)
        if server._ground is not None:
            server._ground.close()
            server._ground = None

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])

    def test_config(self):
        r = self.client.get("/api/config")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertGreaterEqual(len(d["sites"]), 3)
        self.assertEqual([b["id"] for b in d["bands"]], ["hf", "vhf", "uhf"])
        self.assertIn("omni", d["antennas"])
        self.assertGreater(d["max_grid_samples"], 0)
        self.assertGreater(d["default_dem_step_m"], 0)

    def test_index_is_served(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("rfgap", r.text.lower())

    def test_buildings_endpoint(self):
        r = self.client.get("/api/buildings")
        if r.status_code == 404:
            self.skipTest("no building footprints on disk")
        d = r.json()
        self.assertEqual(d["type"], "FeatureCollection")
        self.assertTrue(d["features"])
        self.assertIn("height", d["features"][0]["properties"])
        self.assertEqual(d["features"][0]["geometry"]["type"], "Polygon")

    def test_coverage_validation(self):
        r = self.client.post("/api/coverage", json={"max_range_km": 500})
        self.assertEqual(r.status_code, 422)

    def test_coverage_outside_dem_is_rejected(self):
        r = self.client.post("/api/coverage", json={**LINK, "lat": 40.0,
                                                   "lon": 40.0})
        # 404 when tiles exist but none covers the point, 503 with no tiles
        self.assertIn(r.status_code, (404, 503))
        msg = r.json()["detail"]
        self.assertIn("base latitude 40.0000 deg", msg)
        self.assertIn("base longitude 40.0000 deg", msg)

    def test_dem_tile_png(self):
        r = self.client.get("/api/dem/6/52/30.png")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "image/png")
        self.assertTrue(r.content.startswith(b"\x89PNG"))

    def test_dem_tile_zoom_validation(self):
        self.assertEqual(self.client.get("/api/dem/99/0/0.png").status_code, 400)
        self.assertEqual(self.client.get("/api/dem/6/999/0.png").status_code, 400)

    def test_estimate_range(self):
        r = self.client.post("/api/estimate_range", json=LINK)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertGreater(d["free_space_km"], 0)
        self.assertGreater(d["horizon_km"], 0)

    def test_estimate_range_panel_uses_peak_gain(self):
        omni = self.client.post("/api/estimate_range", json=LINK).json()
        panel = self.client.post("/api/estimate_range",
                                 json={**LINK, "antenna": "panel"}).json()
        self.assertAlmostEqual(
            panel["free_space_km"] / omni["free_space_km"],
            10.0 ** 0.5, delta=0.02)

    def test_estimate_range_grows_with_power(self):
        low = self.client.post("/api/estimate_range",
                               json={**LINK, "power_w": 1.0}).json()
        high = self.client.post("/api/estimate_range",
                                json={**LINK, "power_w": 100.0}).json()
        self.assertGreater(high["free_space_km"], low["free_space_km"])
        self.assertEqual(high["horizon_km"], low["horizon_km"])

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_coverage_grid(self):
        body = {**LINK, "max_range_km": 5.0, "azimuth_step_deg": 45.0,
                "range_step_km": 1.0, "altitudes_m": [2.0, 3000.0]}
        r = self.client.post("/api/coverage", json=body)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d["margin_db"]), 2)
        self.assertEqual(len(d["margin_db"][0]), 8)
        self.assertEqual(len(d["margin_db"][0][0]), 5)
        self.assertEqual(len(d["gap_fraction"]), 2)
        self.assertEqual(d["geojson"]["type"], "FeatureCollection")
        self.assertEqual(d["base"]["lat"], 3.139)

    def test_coverage_stream_reports_progress_and_result(self):
        body = {**LINK, "max_range_km": 2.0, "azimuth_step_deg": 45.0,
                "range_step_km": 1.0, "altitudes_m": [2.0]}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "ground", return_value=FlatGround()):
            r = self.client.post("/api/coverage/stream", json=body)
        self.assertEqual(r.status_code, 200)
        lines = [json.loads(ln) for ln in r.text.splitlines() if ln.strip()]
        self.assertEqual(lines[0]["type"], "progress")
        self.assertEqual(lines[-1]["type"], "result")
        self.assertEqual(lines[0]["azimuths_total"], 8)
        self.assertEqual([ln["azimuths_done"] for ln in lines[:-1]],
                         list(range(1, 9)))
        data = lines[-1]["data"]
        self.assertEqual(len(data["margin_db"]), 1)
        self.assertEqual(data["geojson"]["type"], "FeatureCollection")

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile(self):
        body = {**LINK, "lat1": 3.151, "lon1": 101.700,
                "target_height_m": 2.0}
        r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertGreater(len(d["points"]), 10)
        self.assertGreater(d["distance_km"], 1.0)
        self.assertEqual(d["points"][0]["dist_km"], 0.0)
        self.assertIn("margin_db", d["budget"])
        self.assertEqual(d["budget"]["clutter_db"], 0.0)

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile_with_clutter_and_groundwave(self):
        body = {**LINK, "frequency_mhz": 7.0, "lat1": 3.151, "lon1": 101.700,
                "clutter_p": 50.0, "groundwave": True}
        r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)
        b = r.json()["budget"]
        self.assertGreater(b["clutter_db"], 0.0)
        self.assertGreater(b["groundwave_db"], 0.0)

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_long_groundwave_profile_notes_flat_earth_approximation(self):
        body = {**LINK, "frequency_mhz": 7.0, "lat1": 3.139,
                "lon1": 102.8, "groundwave": True}
        r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(any("residue series beyond 41.8 km" in n
                            for n in r.json()["notes"]))

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_coverage_groundwave_above_30_mhz_is_skipped(self):
        body = {**LINK, "frequency_mhz": 127.0, "groundwave": True,
                "max_range_km": 3.0, "azimuth_step_deg": 45.0,
                "range_step_km": 1.0, "altitudes_m": [2.0]}
        r = self.client.post("/api/coverage", json=body)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(any("only valid up to 30 MHz" in n
                            for n in d["notes"]))
        self.assertIsNotNone(d["margin_db"][0][0][0])

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile_groundwave_above_30_mhz_is_skipped(self):
        body = {**LINK, "frequency_mhz": 127.0, "groundwave": True,
                "lat1": 3.151, "lon1": 101.700}
        r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["budget"]["groundwave_db"], 0.0)
        self.assertTrue(any("only valid up to 30 MHz" in n
                            for n in d["notes"]))

    def test_coverage_rejects_bad_altitudes(self):
        for altitudes in ([-1.0], [], [10_001.0]):
            r = self.client.post(
                "/api/coverage",
                json={**LINK, "max_range_km": 2.0, "azimuth_step_deg": 45.0,
                      "range_step_km": 1.0, "altitudes_m": altitudes})
            self.assertEqual(r.status_code, 422, altitudes)

    def test_coverage_rejects_oversized_grid(self):
        body = {**LINK, "max_range_km": 15.0, "azimuth_step_deg": 0.1,
                "range_step_km": 0.01, "altitudes_m": [2.0, 300.0],
                "dem_step_m": 1.0}
        r = self.client.post("/api/coverage", json=body)
        self.assertEqual(r.status_code, 422)
        self.assertIn("too large", r.json()["detail"])

    def test_reported_scenario_is_within_the_work_limit(self):
        # 96 km, 5 deg, 1 km ranges, 120 m DEM, four altitudes: the grid
        # that used to be rejected must stay runnable.
        req = server.GridRequest(**{
            **LINK, "max_range_km": 96.0, "azimuth_step_deg": 5.0,
            "range_step_km": 1.0,
            "altitudes_m": [2.0, 300.0, 3000.0, 10_000.0]})
        self.assertLessEqual(server.grid_samples(req),
                             server.MAX_GRID_SAMPLES)

    def test_profile_rejects_oversized_profile(self):
        body = {**LINK, "lat1": 5.0, "lon1": 101.687, "step_m": 1.0}
        with mock.patch.object(server, "check_dem"):
            r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 422)
        self.assertIn("too long", r.json()["detail"])

    def test_profile_clutter_is_skipped_for_air_target(self):
        body = {**LINK, "lat1": 3.151, "lon1": 101.700,
                "target_height_m": 3000.0, "clutter_p": 50.0}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "ground", return_value=FlatGround()):
            r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["budget"]["clutter_db"], 0.0)
        self.assertTrue(any("clutter skipped" in n for n in d["notes"]))

    def test_coverage_layer_with_no_assessed_cells_returns_null(self):
        res = CoverageResult(
            lat=3.139, lon=101.687, tx_alt_m=20.0,
            azimuths_deg=np.array([0.0, 180.0]),
            ranges_km=np.array([1.0]),
            altitudes_m=np.array([2.0]),
            margin_db=np.full((1, 2, 1), np.nan),
            status=np.zeros((1, 2, 1), dtype=np.uint8),
            gap_threshold_db=0.0, notes=[])
        body = {**LINK, "max_range_km": 5.0, "range_step_km": 1.0,
                "altitudes_m": [2.0]}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "build_coverage", return_value=res):
            r = self.client.post("/api/coverage", json=body)
        self.assertEqual(r.status_code, 200)
        row = r.json()["gap_fraction"][0]
        self.assertEqual(row["assessed_cells"], 0)
        self.assertIsNone(row["gap_fraction"])
        self.assertIsNone(row["covered_fraction"])

    def test_profile_skywave_budget_and_lower_loss_path(self):
        body = {**LINK, "frequency_mhz": 7.0, "lat1": 3.139,
                "lon1": 103.7, "skywave": True}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "ground", return_value=FlatGround()):
            sky = self.client.post("/api/profile", json=body)
            gw = self.client.post("/api/profile",
                                  json={**body, "groundwave": True,
                                        "skywave": False})
            both = self.client.post("/api/profile",
                                    json={**body, "groundwave": True})
        self.assertEqual(sky.status_code, 200)
        sb = sky.json()["budget"]
        self.assertIsNotNone(sb["skywave_db"])
        self.assertFalse(sb["diffraction_in_total"])
        sw = sky.json()["skywave"]
        self.assertGreaterEqual(sw["hops"], 1)
        self.assertGreater(sw["takeoff_deg"], 0)
        self.assertEqual(sw["virtual_height_km"], 300.0)
        self.assertIsNone(gw.json()["skywave"])
        gb = gw.json()["budget"]
        self.assertTrue(gb["diffraction_in_total"])
        bb = both.json()["budget"]
        used_sky = sb["skywave_db"] <= gb["groundwave_db"]
        self.assertEqual(bb["diffraction_in_total"], not used_sky)
        expected = (bb["fspl_db"] + min(bb["groundwave_db"], bb["skywave_db"])
                    + (0.0 if used_sky else bb["diffraction_db"]))
        self.assertAlmostEqual(bb["total_db"], expected, delta=0.3)

    def test_hf_plan_uses_positions_and_month(self):
        base = {"lat": 3.139, "lon": 101.687,
                "lat1": 5.385, "lon1": 101.687}
        june = self.client.post("/api/hf_plan", json={**base, "skywave_month": 6})
        march = self.client.post("/api/hf_plan", json={**base, "skywave_month": 3})
        self.assertEqual(june.status_code, 200)
        self.assertEqual(march.status_code, 200)
        j, m = june.json(), march.json()
        self.assertAlmostEqual(j["distance_km"], 249.5, places=0)
        self.assertEqual(j["month"], 6)
        self.assertIsNotNone(j["best_frequency_mhz"])
        self.assertGreater(m["fo_f2_mhz"], j["fo_f2_mhz"])
        self.assertGreater(m["muf_mhz"], j["muf_mhz"])
        self.assertGreaterEqual(m["usable_max_mhz"], j["usable_max_mhz"])
        self.assertEqual(len(j["plan"]), 57)  # 2-30 MHz in 0.5 MHz steps
        best = min((r for r in j["plan"] if r["excess_loss_db"] is not None),
                   key=lambda r: r["excess_loss_db"])
        self.assertEqual(best["frequency_mhz"], j["best_frequency_mhz"])
        self.assertEqual(best["excess_loss_db"], j["best_loss_db"])

    def test_hf_plan_skip_zone_has_no_frequency(self):
        r = self.client.post("/api/hf_plan",
                             json={"lat": 3.139, "lon": 101.687,
                                   "lat1": 3.149, "lon1": 101.687})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIsNone(d["best_frequency_mhz"])
        self.assertTrue(d["notes"])

    def test_profile_skywave_follows_time_and_sunspot_state(self):
        base = {**LINK, "frequency_mhz": 7.0, "lat1": 3.139,
                "lon1": 103.7, "skywave": True}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "ground", return_value=FlatGround()):
            day = self.client.post(
                "/api/profile",
                json={**base, "skywave_time_utc_hour": 12,
                      "skywave_sunspot_number": 0})
            night = self.client.post(
                "/api/profile",
                json={**base, "skywave_time_utc_hour": 0,
                      "skywave_sunspot_number": 0})
            high = self.client.post(
                "/api/profile",
                json={**base, "skywave_time_utc_hour": 12,
                      "skywave_sunspot_number": 300})
        self.assertEqual(day.status_code, 200)
        self.assertIsNotNone(day.json()["skywave"])
        self.assertIsNone(night.json()["skywave"])
        d = day.json()["skywave"]
        h = high.json()["skywave"]
        self.assertEqual(d["time_utc_hour"], 12)
        self.assertEqual(h["sunspot_number"], 300)
        self.assertGreater(h["muf_mhz"], d["muf_mhz"])
        self.assertEqual(h["month"], 6)

    def test_profile_allows_path_outside_dem(self):
        body = {**LINK, "frequency_mhz": 7.0, "lat1": 10.0,
                "lon1": 101.687, "skywave": True}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "ground",
                                  return_value=MissingEndGround()):
            r = self.client.post("/api/profile", json=body)
            vhf = self.client.post("/api/profile",
                                   json={**LINK, "lat1": 10.0,
                                         "lon1": 101.687})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(any("missing terrain set to 0 m" in n
                            for n in d["notes"]))
        self.assertIsNotNone(d["skywave"])
        self.assertEqual(vhf.status_code, 200)
        v = vhf.json()
        self.assertIn(v["budget"]["status"],
                      ("solid", "marginal", "no_link"))
        self.assertEqual(v["rx_alt_m"], 2.0)  # 0 m terrain + 2 m target
        self.assertTrue(any("missing terrain set to 0 m" in n
                            for n in v["notes"]))
        self.assertIsNone(v["skywave"])

    def test_profile_errors_name_field_and_value(self):
        short = self.client.post("/api/profile",
                                 json={**LINK, "lat1": 3.139,
                                       "lon1": 101.687})
        if HAS_DEM:
            self.assertEqual(short.status_code, 422)
            msg = short.json()["detail"]
            self.assertIn("base latitude 3.1390 deg", msg)
            self.assertIn("base longitude 101.6870 deg", msg)
            self.assertIn("target latitude 3.1390 deg", msg)
            self.assertIn("target longitude 101.6870 deg", msg)
        else:
            # the DEM check runs first (see tools/profile.py), so with no
            # tiles at all the short path is never reached
            self.assertEqual(short.status_code, 503)
        bad = self.client.post("/api/profile",
                               json={**LINK, "lat1": 95.0,
                                     "lon1": 101.687})
        self.assertEqual(bad.status_code, 422)
        err = bad.json()["detail"][0]
        self.assertEqual(err["loc"][-1], "lat1")
        self.assertEqual(err["input"], 95.0)
        nodem = self.client.post("/api/profile",
                                 json={**LINK, "lat": 40.0, "lon": 40.0,
                                       "lat1": 3.151, "lon1": 101.700})
        self.assertIn(nodem.status_code, (404, 503))
        dmsg = nodem.json()["detail"]
        self.assertIn("base latitude 40.0000 deg", dmsg)
        self.assertIn("base longitude 40.0000 deg", dmsg)
        short_nodem = self.client.post(
            "/api/profile",
            json={**LINK, "lat": 40.0, "lon": 40.0,
                  "lat1": 40.0, "lon1": 40.0})
        self.assertIn(short_nodem.status_code, (404, 503))
        self.assertIn("base latitude 40.0000 deg",
                      short_nodem.json()["detail"])

    def test_profile_skywave_above_30_mhz_is_skipped(self):
        body = {**LINK, "frequency_mhz": 127.0, "skywave": True,
                "lat1": 3.151, "lon1": 101.700}
        with mock.patch.object(server, "check_dem"), \
                mock.patch.object(server, "ground", return_value=FlatGround()):
            r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIsNone(d["budget"]["skywave_db"])
        self.assertTrue(any("skywave is only valid for HF" in n
                            for n in d["notes"]))

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile_antenna_requires_no_angles(self):
        body = {**LINK, "antenna": "panel", "lat1": 3.151, "lon1": 101.700}
        r = self.client.post("/api/profile", json=body)
        self.assertEqual(r.status_code, 200)  # server computes azimuth/elevation


class ApiTokenTest(unittest.TestCase):
    """Optional shared token: RFGAP_API_TOKEN protects /api/* except health."""

    def setUp(self):
        self.client = TestClient(app)

    def test_open_when_no_token_is_configured(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RFGAP_API_TOKEN", None)
            self.assertEqual(self.client.get("/api/health").status_code, 200)
            self.assertEqual(self.client.get("/api/config").status_code, 200)

    def test_api_requires_the_token_when_configured(self):
        with mock.patch.dict(os.environ, {"RFGAP_API_TOKEN": "s3cret"}):
            self.assertEqual(self.client.get("/api/config").status_code, 401)
            wrong = {"Authorization": "Bearer nope"}
            self.assertEqual(self.client.get("/api/config", headers=wrong).status_code, 401)
            right = {"Authorization": "Bearer s3cret"}
            self.assertEqual(self.client.get("/api/config", headers=right).status_code, 200)
            # health and the UI itself stay open
            self.assertEqual(self.client.get("/api/health").status_code, 200)
            self.assertEqual(self.client.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
