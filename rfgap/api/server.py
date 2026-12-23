"""FastAPI service for RF coverage and gap analysis.

Run:  python -m uvicorn rfgap.api.server:app --port 8078
Then open http://127.0.0.1:8078/

Endpoints:
  GET  /api/health           - liveness
  GET  /api/config           - sites, bands, defaults for the UI
  POST /api/coverage         - azimuth x range x altitude grid + gap polygons
  POST /api/profile          - one path profile with its loss breakdown
  POST /api/hf_plan          - HF frequency plan from base and target lat/lon
"""
from __future__ import annotations

import json
import math
import os
import queue
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..antenna import AntennaPattern
from ..coverage import build_coverage
from ..dem import Ground
from ..diffraction import K_STANDARD, Profile
from ..gaps import gap_components_to_geojson
from ..geo import bearing_deg, great_circle, haversine_km, horizon_km
from ..hf import (MultiHopSkywave, SkywaveState, frequency_plan,
                  groundwave_constants, long_range_km)
from ..link import RadioLink, analyse_link
from ..surface import load_height_npz, merge_surface

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
WEB = ROOT / "web"
BUILDINGS = DATA / "osm_buildings_kl.npz"
BUILDINGS_GEOJSON = DATA / "osm_buildings_kl.geojson"

SITES = [
    {"id": "kl", "name": "Kuala Lumpur", "lat": 3.139, "lon": 101.687},
    {"id": "kuantan", "name": "Kuantan", "lat": 3.775, "lon": 103.209},
    {"id": "penang", "name": "Bukit Bendera (Penang)", "lat": 5.425, "lon": 100.251},
    {"id": "kota_kinabalu", "name": "Kota Kinabalu", "lat": 5.937, "lon": 116.051},
    {"id": "kuching", "name": "Kuching", "lat": 1.485, "lon": 110.347},
]
BANDS = [
    {"id": "hf", "name": "HF 7 MHz", "frequency_mhz": 7.0},
    {"id": "vhf", "name": "VHF 127 MHz", "frequency_mhz": 127.0},
    {"id": "uhf", "name": "UHF 300 MHz", "frequency_mhz": 300.0},
]
ANTENNAS = ["omni", "monopole", "panel"]

# Work limits for one request: the grid and the profile are computed cell by
# cell in Python, so unbounded step sizes could exhaust memory or hang the
# service.  Defaults use about 0.5 M grid samples and 1 k profile points;
# 50 M grid samples is roughly a minute of computation, with streamed
# progress and a cancel button.
MAX_GRID_SAMPLES = 50_000_000
MAX_PROFILE_POINTS = 200_000
DEFAULT_DEM_STEP_M = 120.0


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    # close the cached DEM datasets on shutdown (rasterio handles)
    global _ground
    if _ground is not None:
        _ground.close()
        _ground = None


app = FastAPI(title="rfgap RF coverage and gap analysis API", lifespan=lifespan)


@app.middleware("http")
async def require_api_token(request: Request, call_next):
    """Optional shared-secret token for /api/* (set RFGAP_API_TOKEN).

    The UI itself stays open so the token prompt can render, and
    /api/health stays open for uptime checks.
    """
    expected = os.environ.get("RFGAP_API_TOKEN", "").strip()
    path = request.url.path
    if expected and path.startswith("/api/") and path != "/api/health":
        auth = request.headers.get("authorization", "")
        supplied = auth[7:] if auth.lower().startswith("bearer ") else ""
        if not secrets.compare_digest(supplied, expected):
            return JSONResponse(
                {"detail": "missing or invalid API token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
    return await call_next(request)

_ground: Ground | None = None
_ground_lock = threading.Lock()
_building_cache: dict[str, object] = {}
_dem_tile_cache: dict[tuple[int, int, int], bytes] = {}
# The DEM theatre the local terrain tiles can sample (Malaysia).
DEM_THEATRE = (99.0, 0.0, 120.0, 8.0)


def ground() -> Ground:
    global _ground
    if _ground is None:
        with _ground_lock:
            if _ground is None:
                _ground = Ground()
    return _ground


def buildings(lat: float, lon: float):
    """Cached building raster if one covers the site, else (None, note)."""
    if not BUILDINGS.is_file():
        return None, "no building raster on disk"
    key = str(BUILDINGS)
    raster = _building_cache.get(key)
    if raster is None:
        raster = load_height_npz(BUILDINGS)
        _building_cache[key] = raster
    if not (raster.west <= lon <= raster.east
            and raster.south <= lat <= raster.north):
        return None, "building raster does not cover this site"
    return raster, f"buildings from {BUILDINGS.name}"


def make_antenna(kind: str, gain_dbi: float, panel_azimuth_deg: float):
    if kind == "monopole":
        return AntennaPattern("monopole", gain_dbi=gain_dbi, name=kind)
    if kind == "panel":
        return AntennaPattern("panel", gain_dbi=gain_dbi + 10.0,
                              azimuth_deg=panel_azimuth_deg,
                              h_beamwidth_deg=60.0, v_beamwidth_deg=20.0,
                              front_to_back_db=25.0, name=kind)
    if kind == "omni":
        return AntennaPattern("isotropic", gain_dbi=gain_dbi, name=kind)
    raise HTTPException(422, f"unknown antenna {kind!r}")


class LinkRequest(BaseModel):
    lat: float = Field(3.139, ge=-90, le=90)
    lon: float = Field(101.687, ge=-180, le=180)
    frequency_mhz: float = Field(127.0, gt=0, le=3000)
    power_w: float = Field(25.0, gt=0)
    tx_height_m: float = Field(15.0, ge=0, le=1000)
    tx_gain_dbi: float = Field(2.0, ge=-10, le=40)
    rx_gain_dbi: float = Field(2.0, ge=-10, le=40)
    antenna: str = "omni"
    panel_azimuth_deg: float = 90.0
    clutter_p: float | None = Field(None, gt=0, lt=100)
    use_buildings: bool = True
    groundwave: bool = False
    skywave: bool = False
    skywave_time_utc_hour: float = Field(12.0, ge=0.0, lt=24.0)
    skywave_month: int = Field(6, ge=1, le=12)
    skywave_sunspot_number: float = Field(100.0, ge=0.0, le=400.0)


class GridRequest(LinkRequest):
    max_range_km: float = Field(15.0, gt=0, le=120)
    azimuth_step_deg: float = Field(5.0, ge=0.1, le=45)
    range_step_km: float = Field(1.0, ge=0.01, le=10)
    altitudes_m: list[Annotated[float, Field(ge=0.0, le=10_000.0)]] = Field(
        default_factory=lambda: [2.0, 300.0, 3000.0, 10_000.0],
        min_length=1, max_length=32)
    gap_threshold_db: float = 0.0
    dem_step_m: float = Field(DEFAULT_DEM_STEP_M, ge=1.0)


class ProfileRequest(LinkRequest):
    lat1: float = Field(..., ge=-90, le=90)
    lon1: float = Field(..., ge=-180, le=180)
    target_height_m: float = Field(2.0, ge=0, le=10000)
    bel_p: float | None = Field(None, gt=0, lt=1)
    step_m: float = Field(120.0, ge=1.0)


class HfPlanRequest(BaseModel):
    lat: float = Field(3.139, ge=-90, le=90)
    lon: float = Field(101.687, ge=-180, le=180)
    lat1: float = Field(..., ge=-90, le=90)
    lon1: float = Field(..., ge=-180, le=180)
    skywave_time_utc_hour: float = Field(12.0, ge=0.0, lt=24.0)
    skywave_month: int = Field(6, ge=1, le=12)
    skywave_sunspot_number: float = Field(100.0, ge=0.0, le=400.0)


def check_dem(lat: float, lon: float) -> None:
    g = ground()
    where = f"base latitude {lat:.4f} deg, base longitude {lon:.4f} deg"
    if not g.available:
        raise HTTPException(503, f"no DEM tiles in {g.dir} ({where})")
    if not g.has_cover(lat, lon):
        raise HTTPException(404, f"no DEM tile covers {where}")


def too_short_error(dist_km: float, lat: float, lon: float,
                    lat1: float, lon1: float) -> HTTPException:
    return HTTPException(
        422,
        f"path is too short ({dist_km:.3f} km): base latitude {lat:.4f} deg, "
        f"base longitude {lon:.4f} deg; target latitude {lat1:.4f} deg, "
        f"target longitude {lon1:.4f} deg")


def build_link(req: LinkRequest) -> RadioLink:
    return RadioLink(
        id="ui", name="ui", frequency_mhz=req.frequency_mhz,
        tx_power_w=req.power_w, tx_height_m=req.tx_height_m,
        tx_gain_dbi=req.tx_gain_dbi, rx_gain_dbi=req.rx_gain_dbi,
        tx_antenna=make_antenna(req.antenna, req.tx_gain_dbi,
                               req.panel_azimuth_deg),
    )


def grid_samples(req: GridRequest) -> int:
    """Rough number of profile samples one coverage grid will compute."""
    n_az = max(1, int(math.ceil(360.0 / req.azimuth_step_deg)))
    n_range = max(1, int(math.floor(req.max_range_km / req.range_step_km)))
    n_ray = int(math.ceil(req.max_range_km * 1000.0 / req.dem_step_m)) + 1
    return n_az * n_range * len(req.altitudes_m) * n_ray


def check_grid_request(req: GridRequest) -> None:
    """Reject grids whose steps are impossible or too expensive."""
    if req.range_step_km > req.max_range_km:
        raise HTTPException(
            422, f"range step ({req.range_step_km} km) is larger than "
                 f"the maximum range ({req.max_range_km} km)")
    work = grid_samples(req)
    if work > MAX_GRID_SAMPLES:
        raise HTTPException(
            422,
            f"coverage grid is too large ({work:,} samples, limit "
            f"{MAX_GRID_SAMPLES:,}): max range {req.max_range_km} km, "
            f"azimuth step {req.azimuth_step_deg} deg, range step "
            f"{req.range_step_km} km, {len(req.altitudes_m)} altitudes, "
            f"DEM step {req.dem_step_m} m")


def coverage_notes(req: GridRequest, res, building_note: str,
                   gw) -> list[str]:
    notes = list(res.notes)
    notes.append(building_note)
    if req.groundwave and gw is None:
        notes.append("ground wave is only valid up to 30 MHz; skipped")
    if gw is not None and req.max_range_km > long_range_km(req.frequency_mhz):
        notes.append(
            f"ground wave uses the residue series beyond "
            f"{long_range_km(req.frequency_mhz):.1f} km")
    return notes


def coverage_payload(res, notes: list[str]) -> dict:
    """One coverage result as the JSON-able shape the UI and tests expect."""
    return {
        "base": {"lat": res.lat, "lon": res.lon,
                 "alt_m": round(res.tx_alt_m, 1)},
        "azimuths_deg": res.azimuths_deg.tolist(),
        "ranges_km": res.ranges_km.tolist(),
        "altitudes_m": res.altitudes_m.tolist(),
        "gap_threshold_db": res.gap_threshold_db,
        "margin_db": [[[None if math.isnan(v) else round(float(v), 1)
                        for v in row] for row in layer]
                      for layer in res.margin_db],
        "gap_fraction": [
            {key: (None if isinstance(val, float) and math.isnan(val) else val)
             for key, val in row.items()}
            for row in res.gap_fraction()
        ],
        "sectors": [res.sector_summary(i) for i in range(len(res.altitudes_m))],
        "geojson": gap_components_to_geojson(res),
        "notes": notes,
    }


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "app": "rfgap", "dem_tiles": len(ground().tiles)}


@app.get("/api/dem/{z}/{x}/{y}.png")
def api_dem_tile(z: int, x: int, y: int) -> Response:
    """Local terrarium raster-DEM tile, so the 3-D map works offline."""
    from ..dem_tiles import (DETAIL_MIN_ZOOM, MAX_ZOOM, MIN_ZOOM, encode_png,
                             terrarium_rgb, tile_bounds, tile_latlon)
    if not (MIN_ZOOM <= z <= MAX_ZOOM):
        raise HTTPException(400, f"zoom must be {MIN_ZOOM}..{MAX_ZOOM}")
    try:
        west, south, east, north = tile_bounds(z, x, y)
    except ValueError as e:
        raise HTTPException(400, str(e))
    key = (z, x, y)
    if key in _dem_tile_cache:
        return Response(content=_dem_tile_cache[key], media_type="image/png")
    w, s, e, n = DEM_THEATRE
    if z < DETAIL_MIN_ZOOM or east < w or west > e or north < s or south > n:
        elev = np.zeros((256, 256))
    else:
        lat, lon = tile_latlon(z, x, y)
        elev = np.asarray(ground().elevations(lat, lon), dtype=float)
        elev = np.where(np.isnan(elev), 0.0, elev)
    png = encode_png(terrarium_rgb(elev))
    if len(_dem_tile_cache) > 256:
        _dem_tile_cache.clear()
    _dem_tile_cache[key] = png
    return Response(content=png, media_type="image/png")


@app.get("/api/config")
def config() -> dict:
    return {"sites": SITES, "bands": BANDS, "antennas": ANTENNAS,
            "dem_dir": str(ground().dir),
            "max_grid_samples": MAX_GRID_SAMPLES,
            "default_dem_step_m": DEFAULT_DEM_STEP_M,
            "buildings": str(BUILDINGS) if BUILDINGS.is_file() else None,
            "buildings_geojson": (str(BUILDINGS_GEOJSON)
                                  if BUILDINGS_GEOJSON.is_file() else None)}


@app.get("/api/elevation")
def api_elevation(lat: float, lon: float) -> dict:
    """Ground elevation (m) from the local DEM for one lat/lon."""
    try:
        value = ground().elevation(lat, lon)
    except Exception:  # pragma: no cover - defensive
        value = None
    return {"lat": lat, "lon": lon,
            "elevation_m": None if value is None else round(float(value), 1)}


@app.get("/api/buildings")
def api_buildings() -> dict:
    """Building footprints with heights (GeoJSON) for the 3-D map layer."""
    if not BUILDINGS_GEOJSON.is_file():
        raise HTTPException(404, "no building footprints on disk")
    return json.loads(BUILDINGS_GEOJSON.read_text(encoding="utf-8"))


@app.post("/api/estimate_range")
def api_estimate_range(req: LinkRequest) -> dict:
    """Link-budget range for the current radio: free-space limit and horizon."""
    link = build_link(req)
    return {"free_space_km": round(link.max_range_km(), 1),
            "horizon_km": round(horizon_km(req.tx_height_m, 2.0), 1)}


@app.post("/api/coverage")
def api_coverage(req: GridRequest) -> dict:
    check_grid_request(req)
    check_dem(req.lat, req.lon)
    raster, building_note = ((None, "buildings off") if not req.use_buildings
                             else buildings(req.lat, req.lon))
    link = build_link(req)
    gw = groundwave_constants(req.frequency_mhz) if req.groundwave else None
    res = build_coverage(
        req.lat, req.lon, link, ground(),
        buildings=raster, max_range_km=req.max_range_km,
        azimuth_step_deg=req.azimuth_step_deg,
        range_step_km=req.range_step_km, altitudes_m=req.altitudes_m,
        dem_step_m=req.dem_step_m, clutter_p=req.clutter_p,
        gap_threshold_db=req.gap_threshold_db, groundwave=gw)
    return coverage_payload(res, coverage_notes(req, res, building_note, gw))


@app.post("/api/coverage/stream")
def api_coverage_stream(req: GridRequest) -> StreamingResponse:
    """Coverage as NDJSON: a progress line per azimuth, then the result.

    Same inputs and result as ``/api/coverage``; the progress events let the
    UI show a bar instead of a frozen button.  The engine itself stays
    synchronous, so a worker thread feeds the lines through a queue.
    """
    check_grid_request(req)
    check_dem(req.lat, req.lon)
    raster, building_note = ((None, "buildings off") if not req.use_buildings
                             else buildings(req.lat, req.lon))
    link = build_link(req)
    gw = groundwave_constants(req.frequency_mhz) if req.groundwave else None

    def generate():
        events: queue.Queue = queue.Queue()
        box: dict = {}

        def work() -> None:
            try:
                box["result"] = build_coverage(
                    req.lat, req.lon, link, ground(),
                    buildings=raster, max_range_km=req.max_range_km,
                    azimuth_step_deg=req.azimuth_step_deg,
                    range_step_km=req.range_step_km,
                    altitudes_m=req.altitudes_m, dem_step_m=req.dem_step_m,
                    clutter_p=req.clutter_p,
                    gap_threshold_db=req.gap_threshold_db, groundwave=gw,
                    progress=lambda done, total: events.put(
                        ("progress", done, total)))
            except Exception as exc:  # noqa: BLE001 - reported in the stream
                box["error"] = exc
            events.put(("done",))

        threading.Thread(target=work, daemon=True).start()
        while True:
            event = events.get()
            if event[0] == "progress":
                yield json.dumps({"type": "progress",
                                  "azimuths_done": event[1],
                                  "azimuths_total": event[2]}) + "\n"
                continue
            if "error" in box:
                yield json.dumps({"type": "error",
                                  "detail": str(box["error"])}) + "\n"
                return
            res = box["result"]
            notes = coverage_notes(req, res, building_note, gw)
            yield json.dumps({"type": "result",
                              "data": coverage_payload(res, notes)}) + "\n"
            return

    return StreamingResponse(generate(), media_type="application/x-ndjson")


@app.post("/api/hf_plan")
def api_hf_plan(req: HfPlanRequest) -> dict:
    """HF skywave frequency plan for the base-to-target path, no DEM."""
    dist_km = haversine_km(req.lat, req.lon, req.lat1, req.lon1)
    if dist_km < 0.05:
        raise too_short_error(dist_km, req.lat, req.lon, req.lat1, req.lon1)
    state = SkywaveState(time_utc_hour=req.skywave_time_utc_hour,
                         month=req.skywave_month,
                         sunspot_number=req.skywave_sunspot_number)
    sky = MultiHopSkywave()
    rows = frequency_plan(sky, distance_km=dist_km, state=state)
    usable = [r for r in rows if r["excess_loss_db"] is not None]
    best = min(usable, key=lambda r: r["excess_loss_db"]) if usable else None
    muf = sky.muf_mhz(dist_km, state)
    fot = sky.fot_mhz(dist_km, state)
    notes = []
    if best is None:
        notes.append("no skywave frequency is usable on this path "
                     "(inside the skip zone or above the MUF)")
    return {
        "distance_km": round(dist_km, 1),
        "muf_mhz": None if muf is None else round(muf, 2),
        "fot_mhz": None if fot is None else round(fot, 2),
        "usable_min_mhz": (round(usable[0]["frequency_mhz"], 1)
                           if usable else None),
        "usable_max_mhz": (round(usable[-1]["frequency_mhz"], 1)
                           if usable else None),
        "best_frequency_mhz": (round(best["frequency_mhz"], 1)
                               if best else None),
        "best_loss_db": (round(best["excess_loss_db"], 1)
                         if best else None),
        "best_hops": best["hops"] if best else None,
        "virtual_height_km": sky.virtual_height_km,
        "fo_f2_mhz": round(sky.fo_f2_mhz(state), 2),
        "time_utc_hour": req.skywave_time_utc_hour,
        "month": req.skywave_month,
        "sunspot_number": req.skywave_sunspot_number,
        "plan": [
            {"frequency_mhz": r["frequency_mhz"],
             "excess_loss_db": (None if r["excess_loss_db"] is None
                                else round(r["excess_loss_db"], 1)),
             "hops": r["hops"]}
            for r in rows
        ],
        "notes": notes,
    }


@app.post("/api/profile")
def api_profile(req: ProfileRequest) -> dict:
    # The base must be on a DEM tile.  A path may leave the local DEM tiles
    # (for example over the sea); missing terrain is set to 0 m and a note
    # says so.
    hf_no_terrain = (req.frequency_mhz <= 30.0
                     and (req.skywave or req.groundwave))
    check_dem(req.lat, req.lon)
    raster, building_note = ((None, "buildings off") if not req.use_buildings
                             else buildings(req.lat, req.lon))
    dist_km = haversine_km(req.lat, req.lon, req.lat1, req.lon1)
    if dist_km < 0.05:
        raise too_short_error(dist_km, req.lat, req.lon, req.lat1, req.lon1)
    n = max(2, int(math.ceil(dist_km * 1000.0 / req.step_m)) + 1)
    if n > MAX_PROFILE_POINTS:
        raise HTTPException(
            422, f"profile is too long ({n:,} points, limit "
                 f"{MAX_PROFILE_POINTS:,}): distance {dist_km:.3f} km with "
                 f"step {req.step_m} m")
    lats, lons = great_circle(req.lat, req.lon, req.lat1, req.lon1, n)
    terrain = np.asarray(ground().elevations(lats, lons), dtype=float)
    missing_dem = bool(np.isnan(terrain).any())
    if missing_dem:
        terrain = np.where(np.isnan(terrain), 0.0, terrain)
    building = (np.zeros(n) if raster is None
                else np.asarray(raster.sample(lats, lons), dtype=float))
    surface = merge_surface(terrain, building)
    step = dist_km * 1000.0 / (n - 1)
    tx_alt = float(terrain[0]) + req.tx_height_m
    rx_alt = float(terrain[-1]) + req.target_height_m
    profile = Profile(surface, step, tx_alt, rx_alt, req.frequency_mhz,
                      K_STANDARD)
    az = bearing_deg(req.lat, req.lon, req.lat1, req.lon1)
    el = math.degrees(math.atan2(rx_alt - tx_alt, dist_km * 1000.0))
    link = build_link(req)
    gw = groundwave_constants(req.frequency_mhz) if req.groundwave else None
    sky_state = SkywaveState(
        time_utc_hour=req.skywave_time_utc_hour,
        month=req.skywave_month,
        sunspot_number=req.skywave_sunspot_number)
    sky = (MultiHopSkywave()
           if req.skywave and req.frequency_mhz <= 30.0 else None)
    # P.2108 assumes a terminal low in the clutter, so it is only applied to
    # low targets (the coverage grid uses the same 10 m cap).
    clutter = (req.clutter_p
               if req.clutter_p is not None and req.target_height_m <= 10.0
               else None)
    res = analyse_link(profile, link, clutter_p=clutter,
                       bel_p=req.bel_p,
                       groundwave=gw, skywave=sky,
                       skywave_state=sky_state,
                       azimuth_deg=az, elevation_deg=el)
    sky_info = None
    if sky is not None:
        best = sky.diagnose(frequency_mhz=req.frequency_mhz,
                            distance_km=dist_km, state=sky_state)
        if best is not None:
            sky_info = {
                "hops": best["hops"],
                "takeoff_deg": round(best["takeoff_deg"], 2),
                "muf_mhz": round(best["muf_mhz"], 2),
                "loss_db": round(best["loss_db"], 1),
                "virtual_height_km": sky.virtual_height_km,
                "fo_f2_mhz": round(sky.fo_f2_mhz(sky_state), 2),
                "time_utc_hour": req.skywave_time_utc_hour,
                "month": req.skywave_month,
                "sunspot_number": req.skywave_sunspot_number,
            }
    los = profile.los_m()
    d_km = np.linspace(0.0, dist_km, n)
    notes = [building_note, "k = 4/3 atmosphere, 30 m Copernicus DEM"]
    if req.groundwave and gw is None:
        notes.append("ground wave is only valid up to 30 MHz; skipped")
    if gw is not None and dist_km > long_range_km(req.frequency_mhz):
        notes.append(
            f"ground wave uses the residue series beyond "
            f"{long_range_km(req.frequency_mhz):.1f} km")
    if missing_dem:
        notes.append("path leaves the DEM coverage; missing terrain set "
                     "to 0 m"
                     + (" (HF path does not use terrain)"
                        if hf_no_terrain else ""))
    if req.skywave and sky is None:
        notes.append("skywave is only valid for HF (up to 30 MHz); skipped")
    if req.clutter_p is not None and clutter is None:
        notes.append(
            "clutter skipped: P.2108 assumes a terminal low in the clutter "
            f"(target height {req.target_height_m:.0f} m is above 10 m)")
    if sky is not None and res.skywave_loss_db is None:
        notes.append("skywave not assessed (skip zone or above the MUF)")
    if gw is not None and sky is not None and res.skywave_loss_db is not None:
        notes.append("ground wave and skywave: lower-loss path used")
    if not res.diffraction_in_total:
        notes.append("skywave path: terrain diffraction is reported but "
                     "not in the total loss")
    return {
        "distance_km": round(dist_km, 3),
        "azimuth_deg": round(az, 1),
        "elevation_deg": round(el, 2),
        "tx_alt_m": round(tx_alt, 1),
        "rx_alt_m": round(rx_alt, 1),
        "points": [
            {"dist_km": round(float(d_km[i]), 3),
             "lat": round(float(lats[i]), 6),
             "lon": round(float(lons[i]), 6),
             "terrain_m": round(float(terrain[i]), 1),
             "surface_m": round(float(surface[i]), 1),
             "los_m": round(float(los[i]), 1)}
            for i in range(n)
        ],
        "edges": [{"index": e.index, "v": round(e.v, 3),
                   "loss_db": round(e.loss_db, 2)} for e in res.edges],
        "skywave": sky_info,
        "budget": {
            "fspl_db": round(res.fspl_db, 1),
            "diffraction_db": round(res.diffraction_loss_db, 1),
            "diffraction_in_total": res.diffraction_in_total,
            "clutter_db": round(res.clutter_loss_db, 1),
            "bel_db": round(res.bel_loss_db, 1),
            "groundwave_db": round(res.groundwave_loss_db, 1),
            "skywave_db": (None if res.skywave_loss_db is None
                           else round(res.skywave_loss_db, 1)),
            "total_db": round(res.total_loss_db, 1),
            "margin_db": round(res.margin_db, 1),
            "status": res.status,
            "tx_gain_dbi": round(res.tx_gain_dbi, 1),
            "rx_gain_dbi": round(res.rx_gain_dbi, 1),
        },
        "notes": notes,
    }


if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
