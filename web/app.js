"use strict";

/* rfgap front-end: geographic map plus the engine's results.
 *
 * The browser is a view: every number comes back from the Python engine.
 * MapLibre supplies geography and 3-D terrain; the gap polygons and the
 * path are overlays.  If the basemap CDN is unreachable the offline style
 * (local Copernicus DEM tiles) still works.
 */

const $ = (id) => document.getElementById(id);
const MAP_STYLE = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
const OFFLINE_STYLE = "./offline-style.json";
/* km per degree of latitude, the same mean earth radius the engine uses
 * (rfgap/geo.py, R_EARTH_KM = 6371.0088 -> 111.195 km/deg). */
const KM_PER_DEG = 111.195;

const state = { config: null, coverage: null, layer: 0, profile: null,
                coverageStale: false };
let profileSeq = 0;  // bumps on clear; a late profile reply with an old seq is dropped
let activeController = null;  // AbortController of the request the Cancel button stops
let coverageBusy = false;
let profileBusy = false;
let cellPopupPinned = false;  // the inspected cell popup survives the mouse leaving

/* Respect the OS "reduce motion" setting for map and scroll animations. */
const prefersReducedMotion = () =>
  !!(window.matchMedia &&
     window.matchMedia("(prefers-reduced-motion: reduce)").matches);
const motionMs = (ms) => (prefersReducedMotion() ? 0 : ms);
const scrollBehavior = () => (prefersReducedMotion() ? "auto" : "smooth");

let map = null;
let mapOnline = true;
let mapWired = false;
let baseMarker = null;
let targetMarker = null;
let clickMode = "base";
let cellPopup = null;

const emptyFC = () => ({ type: "FeatureCollection", features: [] });

function setStatus(text, error = false) {
  const el = $("status");
  el.textContent = text;
  el.title = text;  // the bar is narrow; the full message stays on hover
  el.classList.toggle("error", error);
}

/* One in-flight request at a time can be cancelled from the top bar.  The
 * server keeps computing after an abort; only the reply is dropped. */
function beginRequest() {
  activeController = new AbortController();
  if ($("cancel")) $("cancel").hidden = false;
  return activeController;
}

function endRequest(controller) {
  if (activeController === controller) {
    activeController = null;
    if ($("cancel")) $("cancel").hidden = true;
  }
}

function wasAborted(e) {
  return !!e && e.name === "AbortError";
}

const TOKEN_KEY = "rfgap_api_token";

function apiToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

/* The API may be behind an optional shared token (RFGAP_API_TOKEN on the
 * server). Attach it when we have one; a 401 brings up the token bar. */
function authHeaders(extra = {}) {
  const token = apiToken();
  return token ? { ...extra, Authorization: `Bearer ${token}` } : extra;
}

function isApiUrl(url) {
  try {
    const u = new URL(url, location.href);
    return u.origin === location.origin && u.pathname.startsWith("/api/");
  } catch {
    return false;
  }
}

function noteAuthFailure(res) {
  if (res.status === 401 && $("tokenBar")) $("tokenBar").hidden = false;
}

function initTokenBar() {
  const save = $("tokenSave");
  if (!save) return;
  save.addEventListener("click", () => {
    const value = $("tokenInput").value.trim();
    if (!value) return;
    localStorage.setItem(TOKEN_KEY, value);
    $("tokenInput").value = "";
    $("tokenBar").hidden = true;
    setStatus("token saved - retry the action");
  });
  $("tokenForget").addEventListener("click", () => {
    localStorage.removeItem(TOKEN_KEY);
    setStatus("API token forgotten");
  });
}

initTokenBar();

async function getJSON(url) {
  const res = await fetch(url, { headers: authHeaders() });
  if (!res.ok) {
    noteAuthFailure(res);
    throw new Error(`${res.status} ${res.statusText}`);
  }
  return res.json();
}

const FIELD_NAMES = {
  lat: "base latitude (lat)", lon: "base longitude (lon)",
  lat1: "target latitude (lat1)", lon1: "target longitude (lon1)",
  frequency_mhz: "frequency (MHz)", power_w: "power (W)",
  tx_height_m: "antenna height (m)", target_height_m: "target height (m)",
  tx_gain_dbi: "TX gain (dBi)", rx_gain_dbi: "RX gain (dBi)",
  antenna: "antenna", panel_azimuth_deg: "panel azimuth (deg)",
  clutter_p: "clutter (%)", bel_p: "building entry loss (0-1)",
  skywave_time_utc_hour: "UTC hour", skywave_month: "month",
  skywave_sunspot_number: "sunspots (R)", step_m: "profile step (m)",
  max_range_km: "max range (km)", azimuth_step_deg: "azimuth step (deg)",
  range_step_km: "range step (km)", altitudes_m: "altitudes (m)",
  gap_threshold_db: "gap threshold (dB)", dem_step_m: "DEM step (m)",
};

function formatValidationError(d) {
  const loc = (d.loc || []).filter((k) => !["body", "query", "path"].includes(k));
  const key = loc.join(".");
  const name = FIELD_NAMES[key] || key || "request";
  const value = d.input === undefined ? "" : ` = ${JSON.stringify(d.input)}`;
  return `${name}${value}: ${d.msg || JSON.stringify(d)}`;
}

/* Which panel input each request field maps to, so a validation error can
 * be shown at the field itself.  Keys without a visible control stay on
 * the status line. */
const FIELD_ELEMENTS = {
  lat: "lat", lon: "lon", frequency_mhz: "freq", power_w: "power",
  tx_height_m: "txh", tx_gain_dbi: "txg", rx_gain_dbi: "rxg",
  antenna: "antenna", panel_azimuth_deg: "panelaz", clutter_p: "clutter",
  skywave_time_utc_hour: "skyhour", skywave_month: "skymonth",
  skywave_sunspot_number: "skyssn", max_range_km: "maxrange",
  azimuth_step_deg: "azstep", range_step_km: "rstep", altitudes_m: "alts",
  gap_threshold_db: "threshold", target_height_m: "th",
};

function clearFieldErrors() {
  for (const el of document.querySelectorAll(".field-error")) el.remove();
  for (const el of document.querySelectorAll(".invalid")) {
    el.classList.remove("invalid");
  }
}

function showFieldErrors(details) {
  clearFieldErrors();
  for (const d of details || []) {
    const loc = (d.loc || []).filter((k) => !["body", "query", "path"].includes(k));
    const el = $(FIELD_ELEMENTS[loc.join(".")] || "");
    if (!el) continue;
    el.classList.add("invalid");
    const msg = document.createElement("div");
    msg.className = "field-error";
    msg.textContent = `${d.msg || "invalid value"}` +
      (d.input === undefined ? "" : ` (${JSON.stringify(d.input)})`);
    (el.closest(".field") || el.parentElement).appendChild(msg);
  }
}

async function errorFromResponse(res) {
  let detail = `${res.status} ${res.statusText}`;
  let details = null;
  try {
    const j = await res.json();
    if (j.detail) {
      if (Array.isArray(j.detail)) {
        details = j.detail;
        detail = j.detail.map(formatValidationError).join("; ");
      } else {
        detail = typeof j.detail === "string" ? j.detail
          : JSON.stringify(j.detail);
      }
    }
  } catch { /* keep the status text */ }
  const err = new Error(detail);
  err.details = details || [];
  return err;
}

async function postJSON(url, body, signal) {
  const res = await fetch(url, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) {
    noteAuthFailure(res);
    throw await errorFromResponse(res);
  }
  return res.json();
}

/* Streaming coverage: the server sends one JSON line per azimuth and then
 * the result, so a long grid shows a progress bar instead of a frozen UI. */
async function postCoverageStream(body, signal, onProgress) {
  const res = await fetch("/api/coverage/stream", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) {
    noteAuthFailure(res);
    throw await errorFromResponse(res);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line) continue;
      const msg = JSON.parse(line);
      if (msg.type === "progress") onProgress(msg);
      else if (msg.type === "result") return msg.data;
      else if (msg.type === "error") throw new Error(msg.detail);
    }
  }
  throw new Error("coverage stream ended without a result");
}

function showProgress(fraction) {
  const box = $("progress");
  const bar = $("progressBar");
  if (!box || !bar) return;
  const percent = Math.max(0, Math.min(1, fraction)) * 100;
  box.hidden = false;
  bar.style.width = `${percent}%`;
  box.setAttribute("aria-valuenow", String(Math.round(percent)));
}

function hideProgress() {
  const box = $("progress");
  const bar = $("progressBar");
  if (box) {
    box.hidden = true;
    box.setAttribute("aria-valuenow", "0");
  }
  if (bar) bar.style.width = "0%";
}

function linkBody() {
  const clutter = $("clutter").value.trim();
  return {
    lat: +$("lat").value,
    lon: +$("lon").value,
    frequency_mhz: +$("freq").value,
    power_w: +$("power").value,
    tx_height_m: +$("txh").value,
    tx_gain_dbi: +$("txg").value,
    rx_gain_dbi: +$("rxg").value,
    antenna: $("antenna").value,
    panel_azimuth_deg: +$("panelaz").value,
    clutter_p: clutter === "" ? null : +clutter,
    use_buildings: $("buildings").checked,
    groundwave: $("groundwave").checked,
    skywave: $("skywave").checked,
    skywave_time_utc_hour: +$("skyhour").value,
    skywave_month: Math.round(+$("skymonth").value),
    skywave_sunspot_number: +$("skyssn").value,
  };
}

/* Run buttons are only enabled for a complete, numeric input set (and not
 * while their own request is in flight). */
function numericValue(id) {
  const el = $(id);
  return !!el && el.value.trim() !== "" && Number.isFinite(+el.value);
}

/* Mirrors the server's grid_samples(); the DEM step is the server default,
 * fetched with the config (no copy that can drift). */
function demStepM() {
  return (state.config && state.config.default_dem_step_m) || 120;
}

function gridSamples() {
  const maxRange = +$("maxrange").value;
  const azStep = +$("azstep").value;
  const rangeStep = +$("rstep").value;
  if (!(maxRange > 0) || !(azStep > 0) || !(rangeStep > 0)) return 0;
  const nAz = Math.max(1, Math.ceil(360 / azStep));
  const nRange = Math.max(1, Math.floor(maxRange / rangeStep));
  const nRay = Math.ceil((maxRange * 1000) / demStepM()) + 1;
  return nAz * nRange * parseAltitudes().length * nRay;
}

function maxGridSamples() {
  return (state.config && state.config.max_grid_samples) || 50_000_000;
}

function refreshRunState() {
  const linkOk = ["lat", "lon", "freq", "power", "txh"].every(numericValue);
  const samples = gridSamples();
  const overGrid = samples > maxGridSamples();
  const gridOk = linkOk && ["maxrange", "azstep", "rstep"].every(numericValue)
    && parseAltitudes().length > 0 && !overGrid;
  const targetOk = linkOk && ["tbearing", "trange", "th"].every(numericValue);
  if ($("run")) $("run").disabled = coverageBusy || !gridOk;
  if ($("runprofile")) $("runprofile").disabled = profileBusy || !targetOk;
  const hint = $("gridHint");
  if (hint) {
    hint.textContent = overGrid
      ? `grid too large: about ${samples.toLocaleString()} samples, limit ` +
        `${maxGridSamples().toLocaleString()} - reduce the max range or ` +
        "altitudes, or increase the azimuth/range step"
      : "";
  }
}

/* ------------------------------------------------------------------ */
/* Map                                                                 */
/* ------------------------------------------------------------------ */
async function chooseStyle() {
  if (!navigator.onLine) {
    mapOnline = false;
    return OFFLINE_STYLE;
  }
  // Two attempts with a generous timeout: a transient miss must not pin the
  // whole session to the label-less offline style.
  for (let attempt = 0; attempt < 2; attempt++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 6000);
    try {
      const res = await fetch(MAP_STYLE, { signal: ctrl.signal, mode: "cors" });
      if (res.ok) {
        mapOnline = true;
        return MAP_STYLE;
      }
    } catch { /* retry once, then fall back */ }
    finally { clearTimeout(timer); }
    await new Promise((r) => setTimeout(r, 500));
  }
  mapOnline = false;
  return OFFLINE_STYLE;
}

function setMapNote() {
  const note = $("mapNote");
  if (!note) return;
  if (mapOnline) {
    note.textContent = "basemap: CARTO dark + AWS 3-D terrain";
    return;
  }
  note.innerHTML = 'offline basemap: local DEM only - ' +
    '<a href="#" id="retryBasemap">retry</a>';
  const retry = $("retryBasemap");
  if (retry) {
    retry.addEventListener("click", (e) => {
      e.preventDefault();
      location.reload();
    });
  }
}

async function initMap() {
  const style = await chooseStyle();
  map = new maplibregl.Map({
    container: "map",
    style,
    center: [102.8, 4.1],
    zoom: 6.2,
    pitch: 46,
    bearing: mapOnline ? -14 : 0,
    maxPitch: 78,
    antialias: true,
    // same-origin API requests (DEM tiles) carry the token; external
    // style/basemap requests never do
    transformRequest: (url) =>
      isApiUrl(url) ? { url, headers: authHeaders() } : { url },
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }),
                 "top-right");
  addViewControl();
  map.on("style.load", wireMap);
  map.on("load", wireMap);
  map.on("click", onMapClick);
  map.on("mousemove", onCoverageHover);
  map.on("mouseout", () => {
    if (cellPopup && !cellPopupPinned) cellPopup.remove();
    if (map) map.getCanvas().style.cursor = "";
  });
  map.on("move", updateTargetLift);
  setMapNote();
}

function wireMap() {
  if (!map || mapWired) return;
  try {
    addTerrain();
    addSources();
    addLayers();
    addBuildings();
    applyBuildingsVisibility();
    mapWired = true;
  } catch (e) {
    console.warn("map style not ready yet", e);
  }
}

/* Two extra map buttons: jump back to the base, fit the last coverage. */
function addViewControl() {
  const div = document.createElement("div");
  div.className = "maplibregl-ctrl maplibregl-ctrl-group";
  const mk = (label, title, fn) => {
    const b = document.createElement("button");
    b.type = "button";
    b.title = title;
    b.textContent = label;
    b.addEventListener("click", fn);
    div.appendChild(b);
  };
  mk("\u25CE", "Go to the antenna base", goToBase);
  mk("\u2922", "Fit the coverage extent", () => fitCoverage());
  if (map) map.addControl({ onAdd: () => div, onRemove: () => div.remove() },
                          "top-right");
}

function goToBase() {
  if (!map) return;
  map.easeTo({ center: [+$("lon").value, +$("lat").value],
               zoom: Math.max(map.getZoom(), 12), duration: motionMs(600) });
}

function fitCoverage(duration = 600) {
  const d = state.coverage;
  if (!map || !d) return;
  const r = d.ranges_km[d.ranges_km.length - 1];
  const dlat = r / KM_PER_DEG;
  const dlon = r / (KM_PER_DEG * Math.cos((d.base.lat * Math.PI) / 180));
  map.fitBounds([[d.base.lon - dlon, d.base.lat - dlat],
                 [d.base.lon + dlon, d.base.lat + dlat]],
                { padding: 60, pitch: 0, duration: motionMs(duration) });
}

let buildingsLoaded = false;

async function addBuildings() {
  if (buildingsLoaded) return;
  try {
    const res = await fetch("/api/buildings", { headers: authHeaders() });
    if (!res.ok) return;
    const fc = await res.json();
    buildingsLoaded = true;
    if (!map.getSource("buildings-3d")) {
      map.addSource("buildings-3d", { type: "geojson", data: fc });
    }
    if (!map.getLayer("buildings-3d")) {
      map.addLayer({
        id: "buildings-3d", type: "fill-extrusion", source: "buildings-3d",
        minzoom: 12,
        paint: {
          "fill-extrusion-height": ["get", "height"],
          "fill-extrusion-base": 0,
          "fill-extrusion-opacity": 0.7,
          "fill-extrusion-color": ["interpolate", ["linear"], ["get", "height"],
            0, "#2f3d4d", 40, "#4f6274", 120, "#8fa3bf", 250, "#e2e8f0"],
        },
      });
    }
    applyBuildingsVisibility();
  } catch (e) {
    console.warn("buildings overlay failed", e);
  }
}

function applyBuildingsVisibility() {
  if (!map || !map.getLayer("buildings-3d")) return;
  map.setLayoutProperty("buildings-3d", "visibility",
                        $("buildings").checked ? "visible" : "none");
}

function addTerrain() {
  if (!map.getSource("terrain-dem")) {
    map.addSource("terrain-dem", {
      type: "raster-dem",
      tiles: [
        mapOnline
          ? "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
          : "/api/dem/{z}/{x}/{y}.png",
      ],
      tileSize: 256,
      maxzoom: mapOnline ? 12 : 10,
      encoding: "terrarium",
      attribution: mapOnline
        ? "Elevation: Mapzen / AWS Terrain Tiles"
        : "Elevation: Copernicus GLO-30 via the local engine",
    });
  }
  map.setTerrain({ source: "terrain-dem", exaggeration: 1.25 });
  if (typeof map.setSky === "function") {
    map.setSky({
      "sky-color": "#070d19",
      "horizon-color": "#16233a",
      "fog-color": "#0b1220",
      "sky-horizon-blend": 0.7,
      "horizon-fog-blend": 0.5,
      "fog-ground-blend": 0.75,
    });
  }
}

function addSources() {
  if (!map.getSource("coverage")) map.addSource("coverage", { type: "geojson", data: emptyFC() });
  if (!map.getSource("reach")) map.addSource("reach", { type: "geojson", data: emptyFC() });
  if (!map.getSource("hf-rays")) map.addSource("hf-rays", { type: "geojson", data: emptyFC() });
  if (!map.getSource("gaps")) map.addSource("gaps", { type: "geojson", data: emptyFC() });
  if (!map.getSource("rings")) map.addSource("rings", { type: "geojson", data: emptyFC() });
  if (!map.getSource("path")) map.addSource("path", { type: "geojson", data: emptyFC() });
}

function addLayers() {
  addBandImages();
  if (!map.getLayer("rings-line")) {
    map.addLayer({
      id: "rings-line", type: "line", source: "rings",
      paint: { "line-color": "#4fa3ff", "line-opacity": 0.5,
               "line-width": 1, "line-dasharray": [3, 3] },
    });
  }
  if (!map.getLayer("coverage-fill")) {
    map.addLayer({
      id: "coverage-fill", type: "fill", source: "coverage",
      paint: { "fill-color": "rgba(70,196,107,0.35)", "fill-opacity": 0.6 },
    });
  }
  if (!map.getLayer("reach-line")) {
    map.addLayer({
      id: "reach-line", type: "line", source: "reach",
      paint: { "line-color": "#38bdf8", "line-width": 2.2,
               "line-opacity": 0.95 },
    });
  }
  if (!map.getLayer("gaps-fill")) {
    map.addLayer({
      id: "gaps-fill", type: "fill", source: "gaps",
      paint: { "fill-color": "#f5a623", "fill-opacity": 0.25 },
    });
  }
  if (!map.getLayer("gaps-line")) {
    map.addLayer({
      id: "gaps-line", type: "line", source: "gaps",
      paint: { "line-color": "#f5a623", "line-width": 2.0 },
    });
  }
  if (!map.getLayer("path-line")) {
    map.addLayer({
      id: "path-line", type: "line", source: "path",
      paint: { "line-color": "#e6e8ee", "line-width": 2,
               "line-dasharray": [2, 2] },
    });
  }
  if (!map.getLayer("hf-rays-line")) {
    map.addLayer({
      id: "hf-rays-line", type: "line", source: "hf-rays",
      paint: { "line-color": "#c084fc", "line-width": 1.4,
               "line-opacity": 0.85, "line-dasharray": [2, 2] },
    });
  }
}

function offsetLatLon(lat, lon, bearingDeg, distKm) {
  const rad = (bearingDeg * Math.PI) / 180;
  const dlat = (distKm * Math.cos(rad)) / KM_PER_DEG;
  const dlon = (distKm * Math.sin(rad)) / (KM_PER_DEG * Math.cos((lat * Math.PI) / 180));
  return [lon + dlon, lat + dlat];
}

function coverageCells(data, layerIndex) {
  const feats = [];
  const azs = data.azimuths_deg;
  const rs = data.ranges_km;
  const nAz = azs.length;
  const dAz = 360 / nAz;
  const dr = rs.length > 1 ? rs[1] - rs[0] : rs[0];
  const layer = data.margin_db[layerIndex];
  for (let i = 0; i < nAz; i++) {
    const a0 = azs[i] - dAz / 2;
    const a1 = azs[i] + dAz / 2;
    for (let j = 0; j < rs.length; j++) {
      const margin = layer[i][j];
      const assessed = margin !== null && margin !== undefined &&
        !Number.isNaN(margin);
      const r0 = Math.max(rs[j] - dr / 2, 0.05);
      const r1 = rs[j] + dr / 2;
      const ring = [];
      for (let s = 0; s <= 2; s++) {
        ring.push(offsetLatLon(data.base.lat, data.base.lon,
                               a0 + ((a1 - a0) * s) / 2, r0));
      }
      for (let s = 2; s >= 0; s--) {
        ring.push(offsetLatLon(data.base.lat, data.base.lon,
                               a0 + ((a1 - a0) * s) / 2, r1));
      }
      ring.push(ring[0]);
      feats.push({
        type: "Feature",
        geometry: { type: "Polygon", coordinates: [ring] },
        properties: { margin: assessed ? margin : null, assessed,
                      altitude_m: data.altitudes_m[layerIndex],
                      azimuth_deg: azs[i], range_km: rs[j] },
      });
    }
  }
  return { type: "FeatureCollection", features: feats };
}

function marginExpression(threshold) {
  return ["case",
    ["==", ["get", "assessed"], false], "rgba(143,163,191,0.10)",
    ["<", ["get", "margin"], threshold], "rgba(245,166,35,0.4)",
    ["<", ["get", "margin"], threshold + 10], "rgba(255,209,102,0.3)",
    "rgba(70,196,107,0.16)"];
}

/* The same bands as marginExpression, as pattern image ids for the map. */
function bandExpression(threshold) {
  return ["case",
    ["==", ["get", "assessed"], false], "band-na",
    ["<", ["get", "margin"], threshold], "band-gap",
    ["<", ["get", "margin"], threshold + 10], "band-marginal",
    "band-solid"];
}

/* Band pattern tiles for the map, colour baked in so they read the same
 * whether fill-pattern replaces or overlays fill-color. */
const BAND_TILES = {
  "band-gap": ["gap", "rgba(245,166,35,0.4)"],
  "band-marginal": ["marginal", "rgba(255,209,102,0.3)"],
  "band-solid": ["solid", "rgba(70,196,107,0.16)"],
  "band-na": ["na", "rgba(143,163,191,0.10)"],
};

function addBandImages() {
  for (const [id, [kind, background]] of Object.entries(BAND_TILES)) {
    if (map.hasImage(id)) continue;
    const tile = bandTile(kind, 16, background);
    map.addImage(id, tile.getContext("2d").getImageData(0, 0, 16, 16));
  }
}

function cellFromPoint(point) {
  if (!map || !map.getLayer("coverage-fill")) return null;
  if (map.getLayoutProperty("coverage-fill", "visibility") === "none") return null;
  const feats = map.queryRenderedFeatures(point, { layers: ["coverage-fill"] });
  return feats.length ? feats[0].properties : null;
}

function showCellPopup(properties, lngLat) {
  if (!cellPopup) {
    cellPopup = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
  }
  const where = `${properties.altitude_m} m &middot; ` +
    `az ${Number(properties.azimuth_deg).toFixed(0)}&deg; &middot; ` +
    `${Number(properties.range_km).toFixed(1)} km`;
  const what = properties.assessed === false
    ? "<b>not assessed</b> (no DEM terrain)"
    : `<b>${Number(properties.margin).toFixed(1)} dB</b> margin`;
  cellPopup.setLngLat(lngLat)
    .setHTML(`<div class="cell-tip">${what}<br>${where}</div>`)
    .addTo(map);
}

/* Hover readout for a coverage cell: margin, altitude, bearing and range. */
function onCoverageHover(e) {
  const p = cellFromPoint(e.point);
  if (!p) {
    if (cellPopup && !cellPopupPinned) cellPopup.remove();
    if (map) map.getCanvas().style.cursor = "";
    return;
  }
  showCellPopup(p, e.lngLat);
  map.getCanvas().style.cursor = "crosshair";
}

/* Click/tap in "inspect" mode: pin the cell readout (there is no hover on
 * touch screens, and a pinned popup is easier to read than a tooltip). */
function inspectCoverageAt(point, lngLat) {
  const p = cellFromPoint(point);
  cellPopupPinned = true;
  if (!p) {
    if (cellPopup) cellPopup.remove();
    setStatus("no coverage cell at that point");
    return null;
  }
  showCellPopup(p, lngLat);
  if (p.assessed === false) {
    setStatus(`cell: not assessed (no DEM) at ${p.altitude_m} m, ` +
              `az ${Number(p.azimuth_deg).toFixed(0)} deg, ` +
              `${Number(p.range_km).toFixed(1)} km`);
  } else {
    setStatus(`cell: ${Number(p.margin).toFixed(1)} dB margin at ` +
              `${p.altitude_m} m, az ${Number(p.azimuth_deg).toFixed(0)} deg, ` +
              `${Number(p.range_km).toFixed(1)} km`);
  }
  return p;
}

function ringFeatures(lat, lon, maxRange) {
  const stepKm = Math.max(1, Math.round(maxRange / 5));
  const features = [];
  for (let r = stepKm; r <= maxRange + 1e-9; r += stepKm) {
    const coords = [];
    for (let a = 0; a <= 360; a += 4) {
      const rad = (a * Math.PI) / 180;
      const dlat = (r * Math.cos(rad)) / KM_PER_DEG;
      const dlon = (r * Math.sin(rad)) / (KM_PER_DEG * Math.cos((lat * Math.PI) / 180));
      coords.push([lon + dlon, lat + dlat]);
    }
    features.push({
      type: "Feature",
      geometry: { type: "LineString", coordinates: coords },
      properties: { radius_km: r },
    });
  }
  return { type: "FeatureCollection", features };
}

function applyLayerFilter() {
  if (!map) return;
  const d = state.coverage;
  const h = d ? d.altitudes_m[state.layer] : -1;
  const filter = ["==", ["get", "altitude_m"], h];
  for (const id of ["gaps-fill", "gaps-line"]) {
    if (map.getLayer(id)) map.setFilter(id, filter);
  }
  if (d && map.getSource("coverage")) {
    map.getSource("coverage").setData(coverageCells(d, state.layer));
    if (map.getLayer("coverage-fill")) {
      map.setPaintProperty("coverage-fill", "fill-color",
                           marginExpression(d.gap_threshold_db));
      map.setPaintProperty("coverage-fill", "fill-pattern",
                           bandExpression(d.gap_threshold_db));
    }
    drawReach(d, state.layer);
  }
}

let hfMarkers = [];

function clearHfRays() {
  for (const marker of hfMarkers) marker.remove();
  hfMarkers = [];
  if (map && map.getSource("hf-rays")) map.getSource("hf-rays").setData(emptyFC());
}

/* Clear the chart, budget and skywave hops and drop any profile request
 * that is still running, because its inputs are now out of date. */
function clearProfile() {
  profileSeq++;
  state.profile = null;
  const canvas = $("profile");
  canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
  $("budget").innerHTML = "";
  clearHfRays();
  closeProfileModal();
}

function onModelChange() {
  clearProfile();
  clearHfPlan();
  updateHfControls();
  drawHfRays();
}

/* Any input that is sent in the profile request clears the old result. */
function onProfileInput() {
  clearProfile();
  clearHfPlan();
  drawHfRays();
}

function clearHfPlan() {
  if ($("hfplanResult")) $("hfplanResult").textContent = "";
  if ($("hfplanChart")) $("hfplanChart").innerHTML = "";
}

/* HF: instead of a terrain ring, show rays into the ionosphere and where
 * they land.  A hop at take-off angle theta over a virtual height hv spans
 * d = 2 hv / tan(theta). */
function drawHfRays() {
  if (!map || !map.getSource("hf-rays")) return;
  clearHfRays();
  const freq = +$("freq").value;
  if (!(freq > 0) || freq > 30) return;
  const lat = +$("lat").value;
  const lon = +$("lon").value;
  const bearing = +$("tbearing").value;
  const hv = 300.0;
  const feats = [];
  for (const el of [15, 30, 45, 60, 75]) {
    const d = 2 * hv / Math.tan((el * Math.PI) / 180);
    const end = offsetLatLon(lat, lon, bearing, d);
    feats.push({
      type: "Feature",
      geometry: { type: "LineString", coordinates: [[lon, lat], end] },
      properties: { elevation_deg: el, distance_km: d },
    });
    const node = document.createElement("div");
    node.className = "hf-label";
    node.textContent = `${el}\u00b0 \u00b7 ${Math.round(d)} km`;
    hfMarkers.push(new maplibregl.Marker({ element: node, anchor: "left" })
      .setLngLat(end).addTo(map));
  }
  map.getSource("hf-rays").setData({ type: "FeatureCollection", features: feats });
}

function reachPerAzimuth(d, layerIndex) {
  const layer = d.margin_db[layerIndex];
  return d.azimuths_deg.map((az, i) => {
    let reach = 0;
    for (let j = 0; j < d.ranges_km.length; j++) {
      const m = layer[i][j];
      // contiguous coverage only: stop at the first gap or unassessed cell
      if (m === null || m < d.gap_threshold_db) break;
      reach = d.ranges_km[j];
    }
    return reach;
  });
}

function drawReach(d, layerIndex) {
  if (!map || !map.getSource("reach")) return;
  const reach = reachPerAzimuth(d, layerIndex);
  const coords = reach.map((r, i) =>
    offsetLatLon(d.base.lat, d.base.lon, d.azimuths_deg[i], Math.max(r, 0.1)));
  coords.push(coords[0]);
  map.getSource("reach").setData({
    type: "FeatureCollection",
    features: [{ type: "Feature",
                 geometry: { type: "LineString", coordinates: coords },
                 properties: {} }],
  });
  const finite = reach.filter((r) => r > 0);
  const note = $("reachNote");
  if (note) {
    note.textContent = finite.length
      ? `reach at ${d.altitudes_m[layerIndex]} m: min ${Math.min(...finite).toFixed(1)} km, ` +
        `mean ${(finite.reduce((s, v) => s + v, 0) / finite.length).toFixed(1)} km, ` +
        `max ${Math.max(...finite).toFixed(1)} km (${finite.length}/${reach.length} bearings covered)`
      : `reach at ${d.altitudes_m[layerIndex]} m: no bearing covered`;
  }
}

async function placeBase() {
  if (!map) return;
  const lat = +$("lat").value;
  const lon = +$("lon").value;
  if (!baseMarker) {
    baseMarker = new maplibregl.Marker({ color: "#4fa3ff", draggable: true });
    baseMarker.on("dragend", onBaseDragged);
  }
  baseMarker.setLngLat([lon, lat]).addTo(map);
  const baseLabel = `${lat.toFixed(4)}, ${lon.toFixed(4)}`;
  if ($("baseCoords")) $("baseCoords").textContent = baseLabel;
  try {
    const r = await getJSON(`/api/elevation?lat=${lat}&lon=${lon}`);
    // ignore a stale reply if the location changed while we waited
    if (lat !== +$("lat").value || lon !== +$("lon").value) return;
    if (r && r.elevation_m !== null && r.elevation_m !== undefined &&
        $("baseCoords")) {
      $("baseCoords").textContent = baseLabel + ` · ground ${r.elevation_m} m`;
    }
  } catch { /* keep the plain label */ }
}

function onBaseDragged() {
  snapshotMapState();
  const p = baseMarker.getLngLat();
  $("lat").value = p.lat.toFixed(4);
  $("lon").value = p.lng.toFixed(4);
  placeBase();
  refreshTarget();
  markCoverageStale();
  saveUiState();
  setStatus("antenna base moved - run coverage");
  refreshRunState();
}

/* One level of undo for a map click or marker drag (the click modes make
 * accidental moves easy). */
let mapUndo = null;

function snapshotMapState() {
  const fields = {};
  for (const id of ["lat", "lon", "tbearing", "trange"]) {
    fields[id] = $(id).value;
  }
  mapUndo = {
    fields,
    stale: state.coverageStale,
    tag: $("gridTag")
      ? { text: $("gridTag").textContent, cls: $("gridTag").className }
      : null,
  };
  if ($("undoMap")) $("undoMap").hidden = false;
}

function clearMapUndo() {
  mapUndo = null;
  if ($("undoMap")) $("undoMap").hidden = true;
}

function undoMapChange() {
  if (!mapUndo) return;
  for (const [id, value] of Object.entries(mapUndo.fields)) {
    $(id).value = value;
  }
  if (!mapUndo.stale && state.coverageStale) {
    state.coverageStale = false;
    if ($("resultBlock")) $("resultBlock").classList.remove("stale");
    if ($("gridTag") && mapUndo.tag) {
      $("gridTag").textContent = mapUndo.tag.text;
      $("gridTag").className = mapUndo.tag.cls;
    }
    setCoverageOpacity(false);
  }
  clearMapUndo();
  placeBase();
  refreshTarget();
  setStatus("map change undone");
  refreshRunState();
}

function targetLatLon() {
  const lat = +$("lat").value;
  const lon = +$("lon").value;
  const brg = +$("tbearing").value;
  const rng = +$("trange").value;
  const rad = (brg * Math.PI) / 180;
  const dlat = (rng * Math.cos(rad)) / KM_PER_DEG;
  const dlon = (rng * Math.sin(rad)) / (KM_PER_DEG * Math.cos((lat * Math.PI) / 180));
  return [lat + dlat, lon + dlon];
}

function syncTargetFields() {
  const [lat, lon] = targetLatLon();
  $("tlat").value = lat.toFixed(6);
  $("tlon").value = lon.toFixed(6);
}

function updateTargetMarker() {
  if (!map) return;
  const lat = +$("tlat").value;
  const lon = +$("tlon").value;
  if (!targetMarker) {
    const node = document.createElement("div");
    node.className = "target-pin";
    node.innerHTML = '<span class="lift"><span class="dot"></span><span class="lbl"></span></span>';
    targetMarker = new maplibregl.Marker({ element: node, anchor: "left",
                                           draggable: true });
    targetMarker.on("dragend", onTargetDragged);
  }
  targetMarker.setLngLat([lon, lat]).addTo(map);
  const h = +$("th").value;
  const lbl = targetMarker.getElement().querySelector(".lbl");
  if (lbl) lbl.textContent = `TARGET ${h} m (${Math.round(h * 3.28084)} ft)`;
  if ($("targetTag")) {
    const tlat = +$("tlat").value;
    const tlon = +$("tlon").value;
    const bearing = +$("tbearing").value;
    const range = +$("trange").value;
    let tag = `${bearing.toFixed(0)} deg / ${range.toFixed(1)} km`;
    $("targetTag").textContent = tag;
    getJSON(`/api/elevation?lat=${tlat}&lon=${tlon}`)
      .then((r) => {
        // drop stale replies if the target moved while we waited
        if (tlat !== +$("tlat").value || tlon !== +$("tlon").value) return;
        if (r && r.elevation_m !== null && r.elevation_m !== undefined &&
            $("targetTag")) {
          $("targetTag").textContent = tag + ` · ground ${r.elevation_m} m`;
        }
      }).catch(() => {});
  }
  updateTargetLift();
  drawTargetLine();
}

function updateTargetLift() {
  if (!map || !targetMarker) return;
  const lat = +$("tlat").value;
  const alt = +$("th").value;
  const mpp = Math.max(
    156543.03392 * Math.cos((lat * Math.PI) / 180) / Math.pow(2, map.getZoom()), 1e-6);
  const dy = Math.min((Math.max(alt, 0) / mpp) * Math.cos(map.getPitch() * Math.PI / 180), 120);
  const lift = targetMarker.getElement().querySelector(".lift");
  if (lift) lift.style.transform = `translateY(${-dy}px)`;
}

function drawTargetLine() {
  if (!map || !map.getSource("path")) return;
  map.getSource("path").setData({
    type: "FeatureCollection",
    features: [{
      type: "Feature",
      geometry: {
        type: "LineString",
        coordinates: [
          [+$("lon").value, +$("lat").value],
          [+$("tlon").value, +$("tlat").value],
        ],
      },
      properties: {},
    }],
  });
}

function refreshTarget() {
  syncTargetFields();
  updateTargetMarker();
  onProfileInput();
}

function setTargetFromMap(lat, lon) {
  const lat0 = +$("lat").value;
  const lon0 = +$("lon").value;
  const north = (lat - lat0) * KM_PER_DEG;
  const east = (lon - lon0) * KM_PER_DEG * Math.cos((lat0 * Math.PI) / 180);
  const bearing = ((Math.atan2(east, north) * 180) / Math.PI + 360) % 360;
  $("tbearing").value = bearing.toFixed(1);
  $("trange").value = Math.hypot(north, east).toFixed(1);
  refreshTarget();
}

function onTargetDragged() {
  snapshotMapState();
  const p = targetMarker.getLngLat();
  setTargetFromMap(p.lat, p.lng);
  saveUiState();
  setStatus("target moved - run profile");
  refreshRunState();
}

function onMapClick(e) {
  const lat = e.lngLat.lat;
  const lon = e.lngLat.lng;
  if (clickMode === "inspect") {
    inspectCoverageAt(e.point, e.lngLat);
    return;
  }
  cellPopupPinned = false;
  if (cellPopup) cellPopup.remove();
  snapshotMapState();
  const wantsTarget = (e.originalEvent && e.originalEvent.shiftKey) ||
    clickMode === "target";
  if (wantsTarget) {
    setTargetFromMap(lat, lon);
    saveUiState();
    setStatus("target set - run profile");
  } else {
    $("lat").value = lat.toFixed(4);
    $("lon").value = lon.toFixed(4);
    placeBase();
    refreshTarget();
    markCoverageStale();
    saveUiState();
    setStatus("antenna base set - run coverage");
  }
  refreshRunState();
}

function drawCoverageOnMap(data) {
  if (!map) return;
  placeBase();
  if (map.getSource("rings")) {
    map.getSource("rings").setData(
      ringFeatures(data.base.lat, data.base.lon,
                   data.ranges_km[data.ranges_km.length - 1]));
  }
  if (map.getSource("gaps")) map.getSource("gaps").setData(data.geojson);
  applyLayerFilter();
  fitCoverage(800);
}

function drawPathOnMap(data) {
  if (!map) return;
  updateTargetMarker();
  if (!map.getSource("path")) return;
  map.getSource("path").setData({
    type: "FeatureCollection",
    features: [{
      type: "Feature",
      geometry: {
        type: "LineString",
        coordinates: data.points.map((p) => [p.lon, p.lat]),
      },
      properties: {},
    }],
  });
}

/* Skywave hops along the profile: split the path into equal ground hops and
 * mark each reflection point and the take-off angle. */
function drawSkywaveOnMap(data) {
  if (!map || !map.getSource("hf-rays")) return;
  clearHfRays();
  const sw = data.skywave;
  if (!sw) return;
  const pts = data.points;
  const last = pts.length - 1;
  const at = (f) => pts[Math.round(Math.min(Math.max(f, 0), 1) * last)];
  const feats = [];
  for (let i = 0; i < sw.hops; i++) {
    const seg = [];
    const steps = 8;
    for (let s = 0; s <= steps; s++) {
      const f = (i + s / steps) / sw.hops;
      const p = at(f);
      seg.push([p.lon, p.lat]);
    }
    feats.push({
      type: "Feature",
      geometry: { type: "LineString", coordinates: seg },
      properties: { hop: i + 1 },
    });
  }
  map.getSource("hf-rays").setData({ type: "FeatureCollection", features: feats });
  for (let i = 1; i < sw.hops; i++) {
    const p = at(i / sw.hops);
    const node = document.createElement("div");
    node.className = "hf-label";
    node.textContent = `H${i}`;
    hfMarkers.push(new maplibregl.Marker({ element: node, anchor: "left" })
      .setLngLat([p.lon, p.lat]).addTo(map));
  }
  const p0 = at(0.5 / sw.hops);
  const label = document.createElement("div");
  label.className = "hf-label";
  label.textContent = `${sw.hops} hop${sw.hops > 1 ? "s" : ""} \u00b7 takeoff ` +
    `${sw.takeoff_deg.toFixed(1)}\u00b0 \u00b7 hv ${sw.virtual_height_km} km` +
    (sw.muf_mhz !== undefined ? ` \u00b7 MUF ${sw.muf_mhz} MHz` : "");
  hfMarkers.push(new maplibregl.Marker({ element: label, anchor: "left" })
    .setLngLat([p0.lon, p0.lat]).addTo(map));
}

/* ------------------------------------------------------------------ */
/* Data and panels                                                     */
/* ------------------------------------------------------------------ */
async function init() {
  await initMap();
  try {
    const cfg = await getJSON("/api/config");
    state.config = cfg;
    for (const b of cfg.bands) {
      const o = document.createElement("option");
      o.value = b.id;
      o.textContent = b.name;
      $("band").appendChild(o);
    }
    $("band").value = "vhf";
    $("band").addEventListener("change", () => {
      const b = cfg.bands.find((x) => x.id === $("band").value);
      if (b) $("freq").value = b.frequency_mhz;
      onModelChange();
    });
    placeBase();
    syncTargetFields();
    updateTargetMarker();
    updateTargetHeightHint();
    syncFeetFromMetres();
    updateHfControls();
    drawHfRays();
    refreshLayerOptions(parseAltitudes());
    drawPolar();
    $("alts").addEventListener("input", () => {
      // after a run the layer select belongs to the displayed grid, not to
      // the text being typed (which only marks the result stale)
      if (!state.coverage) refreshLayerOptions(parseAltitudes());
    });
    // restore the last session, then keep it saved on every edit
    $("panel").addEventListener("input", saveUiState);
    $("panel").addEventListener("change", saveUiState);
    restoreUiState();
    updateRangeEstimate();
    refreshRunState();
    // remember legend open/closed state
    const legendDetails = document.querySelector("#legend details");
    if (legendDetails) {
      const saved = localStorage.getItem("rfgap_legend_open");
      if (saved !== null) legendDetails.open = saved === "1";
      legendDetails.addEventListener("toggle", () => {
        localStorage.setItem("rfgap_legend_open", legendDetails.open ? "1" : "0");
      });
    }
  } catch (e) {
    setStatus(`config failed: ${e.message}`, true);
  }
}

function parseAltitudes() {
  return $("alts").value.split(",")
    .map((s) => s.trim())
    .filter((s) => s !== "")
    .map((s) => +s)
    .filter((v) => !Number.isNaN(v));
}

let maxRangeTouched = false;

async function updateRangeEstimate() {
  try {
    const est = await postJSON("/api/estimate_range", linkBody());
    const targetRange = +$("trange").value || 0;
    const suggested = Math.max(Math.min(est.free_space_km, est.horizon_km), targetRange);
    const capped = Math.min(suggested, 120);
    const free = est.free_space_km > 120 ? ">120" : est.free_space_km.toFixed(0);
    $("rangeHint").textContent =
      `link budget: ${free} km free space, ` +
      `${est.horizon_km.toFixed(0)} km radio horizon` +
      (maxRangeTouched ? "" : ` - using ${Math.ceil(capped)} km`) +
      (+$("freq").value <= 30
        ? " (HF: skywave reaches far beyond this grid - use the profile)"
        : "");
    if (!maxRangeTouched) {
      const next = Math.ceil(capped);
      if ($("maxrange").value !== String(next)) {
        $("maxrange").value = next;
        markCoverageStale();
      }
    }
  } catch (e) {
    $("rangeHint").textContent = `range estimate failed: ${e.message}`;
  }
}

function ensureRangeCoversTarget() {
  const targetRange = +$("trange").value || 0;
  const limit = 120;
  if (targetRange > +$("maxrange").value) {
    $("maxrange").value = Math.min(Math.ceil(targetRange), limit);
    $("rangeHint").textContent += targetRange > limit
      ? ` (target at ${targetRange} km is beyond the ${limit} km grid limit - using ${limit} km)`
      : ` (extended to cover the target at ${targetRange} km)`;
  }
}

function formatFeet(hM) {
  const ft = hM * 3.28084;
  return Math.abs(ft - Math.round(ft)) < 0.05
    ? String(Math.round(ft)) : ft.toFixed(1);
}

function syncFeetFromMetres() {
  const h = +$("th").value;
  if (Number.isFinite(h)) $("thft").value = formatFeet(h);
}

function updateTargetHeightHint() {
  const h = +$("th").value;
  $("thHint").textContent = `${h} m = ${Math.round(h * 3.28084)} ft`;
}

function updateHfControls() {
  const hf = +$("freq").value <= 30;
  const groundwave = $("groundwave");
  groundwave.disabled = !hf;
  if (!hf) groundwave.checked = false;
  const skywave = $("skywave");
  skywave.disabled = !hf;
  if (!hf) skywave.checked = false;
  for (const id of ["skyhour", "skymonth", "skyssn"]) $(id).disabled = !hf;
  $("hfplan").disabled = !hf;
  // collapse the HF-only inputs when not on an HF band
  const grid = document.querySelector(".grid3");
  if (grid) grid.style.display = hf ? "" : "none";
  for (const id of ["groundwave", "skywave"]) {
    const el = $(id);
    if (el && el.parentElement) el.parentElement.style.display = hf ? "" : "none";
  }
  if ($("hfplan")) $("hfplan").style.display = hf ? "" : "none";
  const hfResult = $("hfplanResult");
  if (hfResult) hfResult.style.display = hf ? "" : "none";
  // HF: hide the terrain-derived overlays (skywave is not a terrain effect)
  for (const id of ["coverage-fill", "reach-line", "gaps-fill", "gaps-line",
                    "rings-line"]) {
    if (map && map.getLayer(id)) {
      map.setLayoutProperty(id, "visibility", hf ? "none" : "visible");
    }
  }
}

function refreshLayerOptions(altitudes) {
  stopLayerPlay();
  const sel = $("layer");
  const previous = sel.value;
  sel.innerHTML = "";
  if (!altitudes.length) {
    const o = document.createElement("option");
    o.value = "0";
    o.textContent = "run coverage first";
    o.disabled = true;
    o.selected = true;
    sel.appendChild(o);
    sel.disabled = true;
    if ($("layerPlay")) $("layerPlay").disabled = true;
    return;
  }
  sel.disabled = false;
  altitudes.forEach((h, i) => {
    const o = document.createElement("option");
    o.value = i;
    o.textContent = `${h} m`;
    sel.appendChild(o);
  });
  sel.value = previous && +previous < altitudes.length ? previous : "0";
  if ($("layerPlay")) $("layerPlay").disabled = altitudes.length < 2;
}

function setCoverageOpacity(dim) {
  if (!map) return;
  const set = (id, prop, value) => {
    if (map.getLayer(id)) map.setPaintProperty(id, prop, value);
  };
  set("coverage-fill", "fill-opacity", dim ? 0.18 : 0.6);
  set("gaps-fill", "fill-opacity", dim ? 0.08 : 0.25);
  set("gaps-line", "line-opacity", dim ? 0.25 : 1.0);
  set("reach-line", "line-opacity", dim ? 0.25 : 0.95);
}

/* The displayed coverage no longer matches the inputs: dim it everywhere
 * instead of silently showing old numbers as if they were current. */
function markCoverageStale() {
  if (!state.coverage || state.coverageStale) return;
  state.coverageStale = true;
  if ($("resultBlock")) $("resultBlock").classList.add("stale");
  if ($("gridTag")) {
    $("gridTag").textContent = "stale";
    $("gridTag").className = "tag warn";
  }
  setCoverageOpacity(true);
}

function clearCoverage() {
  state.coverage = null;
  state.coverageStale = false;
  if ($("resultBlock")) $("resultBlock").classList.remove("stale");
  if ($("download")) $("download").disabled = true;
  if ($("downloadMargin")) $("downloadMargin").disabled = true;
  if ($("gridTag")) { $("gridTag").textContent = "idle"; $("gridTag").className = "tag"; }
  if ($("summary")) {
    $("summary").className = "empty";
    $("summary").textContent = "Run a coverage to see the gap summary.";
  }
  if ($("sectors")) $("sectors").innerHTML = "";
  if ($("reachNote")) $("reachNote").textContent = "";
  if (map) {
    for (const src of ["coverage", "reach", "gaps"]) {
      if (map.getSource(src)) map.getSource(src).setData(emptyFC());
    }
  }
  cellPopupPinned = false;
  if (cellPopup) cellPopup.remove();
  stopLayerPlay();
  drawPolar();
}

function applyCoverageResult(data) {
  state.coverage = data;
  state.coverageStale = false;
  state.layer = 0;
  if ($("resultBlock")) $("resultBlock").classList.remove("stale");
  setCoverageOpacity(false);
  cellPopupPinned = false;
  if (cellPopup) cellPopup.remove();
  refreshLayerOptions(data.altitudes_m);
  $("layer").value = "0";
  $("download").disabled = false;
  $("downloadMargin").disabled = false;
  renderSummary();
  renderSectors();
  drawPolar();
  drawCoverageOnMap(data);
  if ($("gridTag")) {
    $("gridTag").textContent = `${data.azimuths_deg.length} x ${data.ranges_km.length}`;
    $("gridTag").className = "tag ok";
  }
  setStatus(`coverage done: ${data.azimuths_deg.length} azimuths x ${data.ranges_km.length} ranges`);
  if ($("resultBlock")) {
    $("resultBlock").scrollIntoView({ block: "nearest",
                                     behavior: scrollBehavior() });
  }
}

function coverageBody() {
  return {
    ...linkBody(),
    max_range_km: +$("maxrange").value,
    azimuth_step_deg: +$("azstep").value,
    range_step_km: +$("rstep").value,
    altitudes_m: parseAltitudes(),
    gap_threshold_db: +$("threshold").value,
  };
}

async function runCoverage() {
  clearFieldErrors();
  stopLayerPlay();
  clearMapUndo();
  coverageBusy = true;
  refreshRunState();
  setStatus("running coverage...");
  ensureRangeCoversTarget();
  const ctrl = beginRequest();
  showProgress(0);
  try {
    const body = coverageBody();
    const sent = JSON.stringify(body);
    const data = await postCoverageStream(body, ctrl.signal, (m) => {
      showProgress(m.azimuths_done / m.azimuths_total);
      setStatus(`running coverage... ${m.azimuths_done}/${m.azimuths_total} azimuths`);
    });
    applyCoverageResult(data);
    // inputs edited while the grid was computing? the result is for the old
    // ones, so do not present it as current
    if (JSON.stringify(coverageBody()) !== sent) markCoverageStale();
  } catch (e) {
    if (wasAborted(e)) {
      setStatus("coverage cancelled");
    } else {
      showFieldErrors(e.details);
      setStatus(`coverage failed: ${e.message}`, true);
    }
  } finally {
    hideProgress();
    endRequest(ctrl);
    coverageBusy = false;
    refreshRunState();
  }
}

function pct(fraction) {
  // the API sends null for an unassessed layer (NaN on the engine side)
  if (fraction === null || fraction === undefined || Number.isNaN(fraction)) {
    return "-";
  }
  return `${(100 * fraction).toFixed(1)}%`;
}

function renderSummary() {
  const d = state.coverage;
  const total = d.azimuths_deg && d.ranges_km
    ? d.azimuths_deg.length * d.ranges_km.length : null;
  const rows = d.gap_fraction.map((r) => {
    const na = total === null ? null : total - r.assessed_cells;
    return `
    <tr><td>${r.height_m} m</td>
    <td>${pct(r.gap_fraction)}</td>
    <td>${pct(r.covered_fraction)}</td>
    <td>${na === null ? "-" : na}</td>
    <td>${r.gap_cells} / ${r.assessed_cells}</td></tr>`;
  }).join("");
  const notes = d.notes.map((n) => `<li>${n}</li>`).join("");
  $("summary").innerHTML = `
    <h3>Gap summary - base ${d.base.lat.toFixed(4)}, ${d.base.lon.toFixed(4)} (${d.base.alt_m} m)</h3>
    <table>
      <thead><tr><th>Altitude</th><th>Gap</th><th>Covered</th><th>N/A</th><th>Gap / assessed</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <p class="caption">Gap and covered are of assessed cells. N/A cells have no DEM terrain: neither gap nor covered.</p>
    <ul class="notes">${notes}</ul>`;
}

function renderSectors() {
  const d = state.coverage;
  if (!d) return;
  const rows = d.sectors[state.layer].map((s) => `
    <tr><td>${s.sector}</td>
    <td>${s.mean_margin_db === null ? "-" : s.mean_margin_db}</td>
    <td>${s.min_margin_db === null ? "-" : s.min_margin_db}</td>
    <td>${s.gap_fraction === null ? "-" : (100 * s.gap_fraction).toFixed(0) + "%"}</td></tr>`).join("");
  $("sectors").innerHTML = `
    <h3>Sectors at ${d.altitudes_m[state.layer]} m</h3>
    <table>
      <thead><tr><th>Sector</th><th>Mean margin dB</th><th>Min dB</th><th>Gap</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

/* Texture per coverage band so the map and polar plot do not rely on colour
 * alone (deuteranopia): hatch = gap, dots = marginal, cross hatch = not
 * assessed, plain = solid. */
function bandTile(kind, size = 8, background = null) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  if (background) {
    g.fillStyle = background;
    g.fillRect(0, 0, size, size);
  }
  if (kind === "gap") {
    g.strokeStyle = "rgba(60,40,0,.6)";
    g.lineWidth = 1.5;
    g.beginPath();
    g.moveTo(0, size);
    g.lineTo(size, 0);
    g.stroke();
  } else if (kind === "marginal") {
    g.fillStyle = "rgba(90,70,0,.55)";
    g.beginPath();
    g.arc(size / 2, size / 2, Math.max(1.2, size / 6), 0, Math.PI * 2);
    g.fill();
  } else if (kind === "na") {
    g.strokeStyle = "rgba(143,163,191,.45)";
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(0, size);
    g.lineTo(size, 0);
    g.stroke();
  }
  return c;
}

function bandPattern(ctx, kind) {
  return ctx.createPattern(bandTile(kind), "repeat");
}

/* Polar sketch of the selected layer: one filled cell per azimuth/range,
 * same colour bands as the map. */
function drawPolar(d = state.coverage, layerIndex = state.layer) {
  const canvas = $("polar");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  if (!d) {
    ctx.fillStyle = "#8fa3bf";
    ctx.font = "18px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Run a coverage to see the polar plot", W / 2, H / 2);
    ctx.textAlign = "left";
    return;
  }
  const cx = W / 2, cy = H / 2, R = Math.min(W, H) / 2 - 26;
  const maxRange = d.ranges_km[d.ranges_km.length - 1];
  const nAz = d.azimuths_deg.length;
  const daz = nAz > 1 ? 360 / nAz : 360;
  const dr = d.ranges_km.length > 1
    ? d.ranges_km[1] - d.ranges_km[0] : d.ranges_km[0];
  const layer = d.margin_db[layerIndex];
  const th = d.gap_threshold_db;
  ctx.strokeStyle = "#243044";
  ctx.fillStyle = "#8fa3bf";
  ctx.font = "16px Segoe UI, sans-serif";
  for (let k = 1; k <= 4; k++) {
    ctx.beginPath();
    ctx.arc(cx, cy, (R * k) / 4, 0, Math.PI * 2);
    ctx.stroke();
  }
  for (const [label, az] of [["N", 0], ["E", 90], ["S", 180], ["W", 270]]) {
    const a = ((az - 90) * Math.PI) / 180;
    ctx.fillText(label, cx + Math.cos(a) * (R + 10) - 5,
                 cy + Math.sin(a) * (R + 10) + 6);
  }
  const patterns = {
    na: bandPattern(ctx, "na"),
    gap: bandPattern(ctx, "gap"),
    marginal: bandPattern(ctx, "marginal"),
  };
  for (let i = 0; i < nAz; i++) {
    const a0 = ((d.azimuths_deg[i] - daz / 2 - 90) * Math.PI) / 180;
    const a1 = ((d.azimuths_deg[i] + daz / 2 - 90) * Math.PI) / 180;
    for (let j = 0; j < d.ranges_km.length; j++) {
      const m = layer[i][j];
      const assessed = m !== null && m !== undefined && !Number.isNaN(m);
      const r0 = Math.max(d.ranges_km[j] - dr / 2, 0) / maxRange * R;
      const r1 = Math.min(d.ranges_km[j] + dr / 2, maxRange) / maxRange * R;
      ctx.beginPath();
      ctx.arc(cx, cy, r1, a0, a1);
      ctx.arc(cx, cy, r0, a1, a0, true);
      ctx.closePath();
      ctx.fillStyle = !assessed ? patterns.na
        : m < th ? "rgba(245,166,35,.85)"
        : m < th + 10 ? "rgba(255,209,102,.75)"
        : "rgba(70,196,107,.55)";
      ctx.fill();
      // second pass: the band texture on top of the colour
      if (assessed && m < th + 10) {
        ctx.fillStyle = m < th ? patterns.gap : patterns.marginal;
        ctx.fill();
      }
    }
  }
  ctx.fillStyle = "#e2e8f0";
  ctx.fillText(`${d.altitudes_m[layerIndex]} m`, 10, 20);
}

let layerTimer = null;

function stopLayerPlay() {
  if (layerTimer !== null) {
    clearInterval(layerTimer);
    layerTimer = null;
  }
  if ($("layerPlay")) $("layerPlay").textContent = "Play";
}

function toggleLayerPlay() {
  if (layerTimer !== null) { stopLayerPlay(); return; }
  const sel = $("layer");
  const btn = $("layerPlay");
  if (!sel || !btn || sel.disabled || sel.options.length < 2) return;
  btn.textContent = "Stop";
  layerTimer = setInterval(() => {
    const n = sel.options.length;
    sel.value = String((Number(sel.value) + 1) % n);
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }, 1000);
}

async function runProfile() {
  const seq = ++profileSeq;
  clearFieldErrors();
  profileBusy = true;
  refreshRunState();
  setStatus("running profile...");
  syncTargetFields();
  const ctrl = beginRequest();
  try {
    const body = {
      ...linkBody(),
      lat1: +$("tlat").value,
      lon1: +$("tlon").value,
      target_height_m: +$("th").value,
    };
    const data = await postJSON("/api/profile", body, ctrl.signal);
    if (seq !== profileSeq) {
      if ($("status").textContent === "running profile...") {
        setStatus("profile input changed - run profile again");
      }
      return;
    }
    state.profile = data;
    drawProfile(data);
    renderBudget(data);
    drawPathOnMap(data);
    drawSkywaveOnMap(data);
    openProfileModal();
    setStatus(`profile done: ${data.distance_km} km at ${data.azimuth_deg} deg`);
  } catch (e) {
    if (wasAborted(e)) {
      if (seq === profileSeq) setStatus("profile cancelled");
      return;
    }
    if (seq !== profileSeq) return;
    clearProfile();
    drawHfRays();
    showFieldErrors(e.details);
    setStatus(`profile failed: ${e.message}`, true);
  } finally {
    endRequest(ctrl);
    profileBusy = false;
    refreshRunState();
  }
}

async function recommendHf() {
  syncTargetFields();
  setStatus("planning HF frequency...");
  $("hfplan").disabled = true;
  try {
    const data = await postJSON("/api/hf_plan", {
      lat: +$("lat").value,
      lon: +$("lon").value,
      lat1: +$("tlat").value,
      lon1: +$("tlon").value,
      skywave_time_utc_hour: +$("skyhour").value,
      skywave_month: Math.round(+$("skymonth").value),
      skywave_sunspot_number: +$("skyssn").value,
    });
    if (data.best_frequency_mhz === null) {
      $("hfplanResult").textContent =
        `${data.distance_km} km - ${data.notes.join("; ")}`;
      $("hfplanChart").innerHTML = "";
      setStatus("no usable HF skywave frequency on this path", true);
      return;
    }
    $("hfplanResult").textContent =
      `${data.distance_km} km \u00b7 MUF ${data.muf_mhz} MHz \u00b7 ` +
      `usable ${data.usable_min_mhz}-${data.usable_max_mhz} MHz \u00b7 ` +
      `best ${data.best_frequency_mhz} MHz (${data.best_hops} hop` +
      `${data.best_hops > 1 ? "s" : ""}, loss ${data.best_loss_db} dB) ` +
      `\u00b7 FOT ${data.fot_mhz} MHz \u00b7 foF2 ${data.fo_f2_mhz} MHz`;
    renderHfPlan(data);
    setStatus(`HF plan done: best ${data.best_frequency_mhz} MHz`);
  } catch (e) {
    setStatus(`HF plan failed: ${e.message}`, true);
  } finally {
    $("hfplan").disabled = +$("freq").value > 30;
  }
}

/* HF plan sweep as a small SVG: excess loss against frequency, with the
 * MUF as a dashed line and the best frequency as a dot. */
function renderHfPlan(d) {
  const el = $("hfplanChart");
  if (!el) return;
  const rows = (d.plan || []).filter((r) => r.excess_loss_db !== null);
  if (!rows.length) { el.innerHTML = ""; return; }
  const W = 320, H = 96, padL = 30, padR = 8, padT = 8, padB = 18;
  const fmin = 2, fmax = 30;
  const losses = rows.map((r) => r.excess_loss_db);
  let lo = Math.min(...losses);
  let hi = Math.max(...losses);
  if (hi - lo < 1) hi = lo + 1;
  const x = (f) => padL + ((f - fmin) / (fmax - fmin)) * (W - padL - padR);
  const y = (l) => padT + ((l - lo) / (hi - lo)) * (H - padT - padB);
  const pts = rows.map((r) =>
    `${x(r.frequency_mhz).toFixed(1)},${y(r.excess_loss_db).toFixed(1)}`).join(" ");
  const parts = [`<svg class="hf-plan" viewBox="0 0 ${W} ${H}" role="img" ` +
                 `aria-label="HF skywave excess loss by frequency">`];
  for (const f of [2, 7, 14, 21, 28]) {
    parts.push(`<line class="axis" x1="${x(f)}" y1="${padT}" x2="${x(f)}" y2="${H - padB}"/>`);
    parts.push(`<text x="${x(f)}" y="${H - 6}" text-anchor="middle">${f}</text>`);
  }
  parts.push(`<text x="${padL - 4}" y="${y(hi) + 3}" text-anchor="end">${hi.toFixed(0)}</text>`);
  parts.push(`<text x="${padL - 4}" y="${y(lo) - 2}" text-anchor="end">${lo.toFixed(0)}</text>`);
  if (d.muf_mhz !== null && d.muf_mhz >= fmin && d.muf_mhz <= fmax) {
    parts.push(`<line class="muf" x1="${x(d.muf_mhz)}" y1="${padT}" ` +
               `x2="${x(d.muf_mhz)}" y2="${H - padB}"/>`);
  }
  parts.push(`<polyline class="curve" points="${pts}"/>`);
  if (d.best_frequency_mhz !== null) {
    const best = rows.find((r) => r.frequency_mhz === d.best_frequency_mhz);
    if (best) {
      parts.push(`<circle class="best" cx="${x(best.frequency_mhz)}" ` +
                 `cy="${y(best.excess_loss_db)}" r="3"/>`);
    }
  }
  parts.push("</svg>");
  el.innerHTML = parts.join("");
}

function drawProfile(d) {
  const canvas = $("profile");
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const padL = 52, padR = 12, padT = 12, padB = 26;
  ctx.clearRect(0, 0, W, H);

  const pts = d.points;
  const xs = (p) => padL + (p.dist_km / d.distance_km) * (W - padL - padR);
  const sw = d.skywave;
  const hvM = sw ? sw.virtual_height_km * 1000 : 0;
  const vals = pts.flatMap((p) => [p.surface_m, p.los_m]);
  vals.push(d.tx_alt_m, d.rx_alt_m);
  if (sw) vals.push(d.tx_alt_m + hvM);
  const minY = Math.min(...vals) - 20;
  const maxY = Math.max(...vals) + 20;
  const ys = (v) => H - padB - ((v - minY) / (maxY - minY)) * (H - padT - padB);

  ctx.strokeStyle = "#1e232d";
  ctx.fillStyle = "#8b93a3";
  ctx.font = "11px Segoe UI, sans-serif";
  for (let i = 0; i <= 4; i++) {
    const v = minY + ((maxY - minY) * i) / 4;
    const y = ys(v);
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    ctx.fillText(`${v.toFixed(0)} m`, 4, y + 4);
  }
  for (let i = 0; i <= 5; i++) {
    const dist = (d.distance_km * i) / 5;
    const x = padL + (i / 5) * (W - padL - padR);
    // keep the end labels inside the canvas
    ctx.textAlign = i === 0 ? "left" : i === 5 ? "right" : "center";
    ctx.fillText(`${dist.toFixed(1)} km`, x, H - 8);
  }
  ctx.textAlign = "left";

  // line-style legend, top right (the skywave note stays top left)
  const legend = [["surface", "#33414f"], ["LOS", "#4fa3ff"],
                  ["edge", "#ff5b5b"]];
  if (sw) legend.push(["skywave", "#c084fc"]);
  let lx = W - padR;
  for (let i = legend.length - 1; i >= 0; i--) {
    const [label, color] = legend[i];
    ctx.textAlign = "right";
    ctx.fillStyle = "#8b93a3";
    ctx.fillText(label, lx, padT + 10);
    const tw = ctx.measureText(label).width;
    ctx.fillStyle = color;
    ctx.fillRect(lx - tw - 14, padT + 5, 10, 6);
    lx -= tw + 24;
  }
  ctx.textAlign = "left";

  ctx.beginPath();
  ctx.moveTo(xs(pts[0]), ys(pts[0].surface_m));
  for (const p of pts) ctx.lineTo(xs(p), ys(p.surface_m));
  ctx.lineTo(xs(pts[pts.length - 1]), H - padB);
  ctx.lineTo(xs(pts[0]), H - padB);
  ctx.closePath();
  ctx.fillStyle = "#33414f";
  ctx.fill();

  ctx.beginPath();
  ctx.moveTo(xs(pts[0]), ys(pts[0].los_m));
  for (const p of pts) ctx.lineTo(xs(p), ys(p.los_m));
  ctx.strokeStyle = "#4fa3ff";
  ctx.setLineDash([6, 4]);
  ctx.stroke();
  ctx.setLineDash([]);

  if (sw) {
    // One arc per hop: rises from the ground at the take-off angle to the
    // virtual height at mid-hop, then back down to the next reflection.
    ctx.strokeStyle = "#c084fc";
    ctx.setLineDash([5, 3]);
    for (let h = 0; h < sw.hops; h++) {
      ctx.beginPath();
      const steps = 24;
      for (let s = 0; s <= steps; s++) {
        const t = s / steps;
        const x = padL + ((h + t) / sw.hops) * (W - padL - padR);
        const alt = d.tx_alt_m + 4 * hvM * t * (1 - t);
        if (s === 0) ctx.moveTo(x, ys(alt));
        else ctx.lineTo(x, ys(alt));
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.fillStyle = "#c084fc";
    ctx.fillText(`${sw.hops} hop${sw.hops > 1 ? "s" : ""} \u00b7 takeoff ` +
      `${sw.takeoff_deg.toFixed(1)}\u00b0 \u00b7 hv ${sw.virtual_height_km} km` +
      (sw.muf_mhz !== undefined ? ` \u00b7 MUF ${sw.muf_mhz} MHz` : ""),
      padL + 6, padT + 12);
  }

  ctx.fillStyle = "#4fa3ff";
  ctx.beginPath(); ctx.arc(xs(pts[0]), ys(d.tx_alt_m), 4, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#d7dce5";
  ctx.beginPath(); ctx.arc(xs(pts[pts.length - 1]), ys(d.rx_alt_m), 4, 0, Math.PI * 2); ctx.fill();

  d.edges.forEach((e, i) => {
    const p = pts[e.index];
    if (!p) return;
    const x = xs(p);
    ctx.strokeStyle = "#ff5b5b";
    ctx.beginPath();
    ctx.moveTo(x, ys(p.surface_m));
    ctx.lineTo(x, ys(p.los_m));
    ctx.stroke();
    ctx.fillStyle = "#ff5b5b";
    // short badges, staggered so neighbouring edges do not overprint;
    // the details are listed under the chart
    ctx.fillText(`S${i + 1}`, x + 3, ys(p.los_m) - 4 - (i % 2) * 12);
  });
}

function renderBudget(d) {
  const b = d.budget;
  const cls = `status-${b.status}`;
  const edgeList = $("edgeList");
  if (edgeList) {
    edgeList.textContent = (d.edges || []).length
      ? "Diffracting edges: " + d.edges.map((e, i) => {
          const p = d.points[e.index];
          return `S${i + 1}${p ? ` at ${p.dist_km} km` : ""}: ` +
                 `${e.loss_db.toFixed(1)} dB (v ${e.v.toFixed(2)})`;
        }).join(" \u00b7 ")
      : "";
  }
  const diffraction = b.diffraction_in_total === false
    ? `${b.diffraction_db} dB (excluded: skywave path)`
    : `${b.diffraction_db} dB`;
  $("budget").innerHTML = `
    <div class="budget">
      <div><span>FSPL</span><strong>${b.fspl_db} dB</strong></div>
      <div><span>Diffraction</span><strong>${diffraction}</strong></div>
      <div><span>Clutter</span><strong>${b.clutter_db} dB</strong></div>
      <div><span>Entry loss</span><strong>${b.bel_db} dB</strong></div>
      <div><span>Ground wave</span><strong>${b.groundwave_db} dB</strong></div>
      <div><span>Skywave</span><strong>${b.skywave_db === null || b.skywave_db === undefined ? "-" : b.skywave_db + " dB"}</strong></div>
      <div><span>Total loss</span><strong>${b.total_db} dB</strong></div>
      <div><span>Margin</span><strong class="${cls}">${b.margin_db} dB</strong></div>
      <div><span>Status</span><strong class="${cls}">${b.status}</strong></div>
    </div>
    <ul class="notes">${(d.notes || []).map((n) => `<li>${n}</li>`).join("")}</ul>`;
}

function downloadBlob(name, blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

/* Profile points as CSV: the same samples the chart draws. */
function profileCsv(d) {
  const rows = ["dist_km,lat,lon,terrain_m,surface_m,los_m"];
  for (const p of d.points) {
    rows.push([p.dist_km, p.lat, p.lon, p.terrain_m, p.surface_m, p.los_m]
      .join(","));
  }
  return rows.join("\n") + "\n";
}

function exportProfileCsv() {
  if (!state.profile) return;
  downloadBlob("rfgap_profile.csv",
               new Blob([profileCsv(state.profile)], { type: "text/csv" }));
}

function exportProfilePng() {
  const canvas = $("profile");
  const a = document.createElement("a");
  a.href = canvas.toDataURL("image/png");
  a.download = "rfgap_profile.png";
  a.click();
}

/* The margin grid of one altitude layer, as CSV. */
function marginCsv(d, layerIndex) {
  const altitude = d.altitudes_m[layerIndex];
  const rows = ["azimuth_deg,range_km,altitude_m,margin_db"];
  d.azimuths_deg.forEach((az, i) => {
    d.ranges_km.forEach((r, j) => {
      const m = d.margin_db[layerIndex][i][j];
      rows.push([az, r, altitude,
                 m === null || m === undefined || Number.isNaN(m) ? "" : m]
        .join(","));
    });
  });
  return rows.join("\n") + "\n";
}

function exportMarginCsv() {
  const d = state.coverage;
  if (!d) return;
  const alt = String(d.altitudes_m[state.layer]).replace(/\./g, "p");
  downloadBlob(`rfgap_margin_${alt}m.csv`,
               new Blob([marginCsv(d, state.layer)], { type: "text/csv" }));
}

$("run").addEventListener("click", runCoverage);
$("runprofile").addEventListener("click", runProfile);
$("hfplan").addEventListener("click", recommendHf);
$("cancel").addEventListener("click", () => {
  if (activeController) activeController.abort();
});
for (const radio of document.querySelectorAll('input[name="clickmode"]')) {
  radio.addEventListener("change", () => {
    if (!radio.checked) return;
    clickMode = radio.value;
    if (clickMode !== "inspect") {
      cellPopupPinned = false;
      if (cellPopup) cellPopup.remove();
    }
  });
}
for (const btn of document.querySelectorAll("[data-view]")) {
  btn.addEventListener("click", () => {
    if (!map) return;
    const view = btn.dataset.view;
    if (view === "plan") {
      map.easeTo({ pitch: 0, bearing: 0, duration: motionMs(700) });
    } else if (view === "oblique") {
      map.easeTo({ pitch: 46, bearing: mapOnline ? -14 : 0, duration: motionMs(700) });
    } else {
      map.easeTo({ pitch: 70, bearing: -20, duration: motionMs(700) });
    }
  });
}
$("layer").addEventListener("change", () => {
  state.layer = +$("layer").value;
  applyLayerFilter();
  renderSectors();
  drawPolar();
});
$("layerPlay").addEventListener("click", toggleLayerPlay);
for (const id of ["tbearing", "trange", "th"]) {
  $(id).addEventListener("input", refreshTarget);
}
$("th").addEventListener("input", () => {
  updateTargetHeightHint();
  syncFeetFromMetres();
});
$("thft").addEventListener("input", () => {
  const ft = parseFloat($("thft").value);
  if (!Number.isFinite(ft)) return;
  // the API caps the target at 10 km; 32808 ft is just above that
  $("th").value = Math.min(+(ft / 3.28084).toFixed(2), 10000);
  updateTargetHeightHint();
  refreshTarget();
});
$("trange").addEventListener("change", updateRangeEstimate);
$("maxrange").addEventListener("input", () => { maxRangeTouched = true; });
$("freq").addEventListener("change", onModelChange);
$("freq").addEventListener("input", () => {
  updateHfControls();
  clearProfile();
  drawHfRays();
});
$("buildings").addEventListener("change", applyBuildingsVisibility);
for (const id of ["freq", "power", "txg", "rxg", "txh", "band", "antenna"]) {
  $(id).addEventListener("change", updateRangeEstimate);
}
for (const id of ["power", "txh", "txg", "rxg", "clutter", "panelaz",
                  "skyhour", "skymonth", "skyssn"]) {
  $(id).addEventListener("input", onProfileInput);
}
for (const id of ["antenna", "buildings", "groundwave", "skywave"]) {
  $(id).addEventListener("change", onProfileInput);
}
for (const id of ["lat", "lon"]) {
  $(id).addEventListener("input", () => {
    placeBase();
    refreshTarget();
  });
}
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), ' +
  'select:not([disabled]), textarea:not([disabled]), ' +
  '[tabindex]:not([tabindex="-1"])';
let lastFocused = null;

function openProfileModal() {
  const pm = $("profileModal");
  if (!pm || !pm.hidden) return;
  lastFocused = document.activeElement;
  pm.hidden = false;
  const card = pm.querySelector(".profile-modal-card") || pm;
  card.focus();
}

function closeProfileModal() {
  const pm = $("profileModal");
  if (!pm || pm.hidden) return;
  pm.hidden = true;
  if (lastFocused && typeof lastFocused.focus === "function") {
    lastFocused.focus();  // give focus back where the user left it
  }
  lastFocused = null;
}

/* Keep Tab inside the open dialog (aria-modal alone does not stop it). */
function trapProfileFocus(e) {
  const pm = $("profileModal");
  if (!pm || pm.hidden || e.key !== "Tab") return;
  const items = [...pm.querySelectorAll(FOCUSABLE)]
    .filter((el) => el.getClientRects().length > 0);
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement;
  const card = pm.querySelector(".profile-modal-card");
  if (e.shiftKey && (active === first || active === card)) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && active === last) {
    e.preventDefault();
    first.focus();
  }
}

const _profileClose = $("profileClose");
if (_profileClose) _profileClose.addEventListener("click", closeProfileModal);
const _profileCsv = $("profileCsv");
if (_profileCsv) _profileCsv.addEventListener("click", exportProfileCsv);
const _profilePng = $("profilePng");
if (_profilePng) _profilePng.addEventListener("click", exportProfilePng);
const _profileModal = $("profileModal");
if (_profileModal) {
  _profileModal.addEventListener("click", (e) => {
    if (e.target === _profileModal) closeProfileModal();
  });
  _profileModal.addEventListener("keydown", trapProfileFocus);
}
const _panelToggle = $("panelToggle");
if (_panelToggle) {
  _panelToggle.addEventListener("click", () => {
    const collapsed = $("panel").classList.toggle("collapsed");
    _panelToggle.textContent = collapsed ? "Show panel" : "Hide panel";
  });
}
/* Esc closes the profile; Ctrl+Enter runs coverage, Ctrl+Shift+Enter the
 * profile (the modal and native button activation are left alone). */
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeProfileModal(); return; }
  if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey)) return;
  if (_profileModal && !_profileModal.hidden) return;
  const tag = e.target && e.target.tagName;
  if (tag === "BUTTON" || tag === "A") return;
  e.preventDefault();
  if (e.shiftKey) {
    if (!$("runprofile").disabled) runProfile();
  } else if (!$("run").disabled) {
    runCoverage();
  }
});
$("download").addEventListener("click", () => {
  if (!state.coverage) return;
  const blob = new Blob([JSON.stringify(state.coverage.geojson, null, 1)],
                       { type: "application/geo+json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "rfgap_gaps.geojson";
  a.click();
  URL.revokeObjectURL(a.href);
});
$("downloadMargin").addEventListener("click", exportMarginCsv);
$("undoMap").addEventListener("click", undoMapChange);

const SCENARIO_FIELDS = [
  "lat", "lon", "band", "freq", "power", "txh", "txg", "rxg", "antenna",
  "panelaz", "clutter", "threshold", "maxrange", "azstep", "rstep",
  "alts", "tbearing", "trange", "th", "skyhour", "skymonth", "skyssn",
];
const SCENARIO_CHECKS = ["buildings", "groundwave", "skywave"];
const UI_STATE_KEY = "rfgap_scenario_v1";

function scenarioState() {
  const out = { version: 1 };
  for (const id of SCENARIO_FIELDS) out[id] = $(id).value;
  for (const id of SCENARIO_CHECKS) out[id] = $(id).checked;
  out.collapsedBlocks = [...document.querySelectorAll("#panel .block")]
    .map((b, i) => (b.classList.contains("collapsed") ? i : -1))
    .filter((i) => i >= 0);
  return out;
}

/* The last scenario survives a reload and is mirrored into the URL hash, so
 * the current setup can be shared as a link.  Same object as export/import. */
function saveUiState() {
  const text = JSON.stringify(scenarioState());
  try {
    localStorage.setItem(UI_STATE_KEY, text);
  } catch { /* private mode or quota: persistence is optional */ }
  try {
    history.replaceState(null, "", "#" + encodeURIComponent(text));
  } catch { /* sandboxed or file: URLs cannot rewrite history */ }
}

function scenarioFromHash() {
  const raw = location.hash.replace(/^#/, "");
  if (!raw) return null;
  try {
    const data = JSON.parse(decodeURIComponent(raw));
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;  // not our payload (an anchor, or a truncated link)
  }
}

function restoreUiState() {
  let data = scenarioFromHash();
  if (!data) {
    try {
      const raw = localStorage.getItem(UI_STATE_KEY);
      if (raw) data = JSON.parse(raw);
    } catch (e) {
      console.warn("saved UI state is unreadable", e);
      return false;
    }
  }
  if (!data || typeof data !== "object") return false;
  // the restored max range is a user value, not an estimate to overwrite
  maxRangeTouched = true;
  try {
    applyScenario(data);
  } catch (e) {
    console.warn("could not restore the saved UI state", e);
    return false;
  }
  return true;
}

function applyScenario(data) {
  if (!data || typeof data !== "object") throw new Error("not a scenario object");
  for (const id of SCENARIO_FIELDS) {
    if (data[id] === undefined) continue;
    $(id).value = data[id];
  }
  for (const id of SCENARIO_CHECKS) {
    if (data[id] === undefined) continue;
    $(id).checked = !!data[id];
  }
  // a saved band that no longer exists (or was blank) must not blank the
  // preset select: fall back to the band that matches the frequency
  const band = $("band");
  if (![...band.options].some((o) => o.value === band.value)) {
    const f = +$("freq").value;
    band.value = f > 0 && f <= 30 ? "hf" : f <= 300 ? "vhf" : "uhf";
  }
  // restore which panel blocks were collapsed
  const collapsed = new Set(Array.isArray(data.collapsedBlocks)
    ? data.collapsedBlocks : []);
  [...document.querySelectorAll("#panel .block")].forEach((block, i) => {
    const isCollapsed = collapsed.has(i);
    block.classList.toggle("collapsed", isCollapsed);
    const title = block.querySelector(".block-title");
    if (title) title.setAttribute("aria-expanded", String(!isCollapsed));
  });
  // keep the derived state in sync
  placeBase();
  syncTargetFields();
  updateTargetMarker();
  updateTargetHeightHint();
  syncFeetFromMetres();
  clearProfile();
  updateHfControls();
  applyBuildingsVisibility();
  clearCoverage();
  refreshLayerOptions(parseAltitudes());
  updateRangeEstimate();
  drawHfRays();
  refreshRunState();
  saveUiState();
}

function exportScenario() {
  const blob = new Blob([JSON.stringify(scenarioState(), null, 1)],
                       { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "rfgap_scenario.json";
  a.click();
  URL.revokeObjectURL(a.href);
}

function importScenario(file) {
  const reader = new FileReader();
  reader.onload = () => {
    try {
      applyScenario(JSON.parse(String(reader.result)));
      setStatus("scenario loaded");
    } catch (e) {
      setStatus(`scenario failed: ${e.message}`, true);
    }
  };
  reader.onerror = () => setStatus("scenario read failed", true);
  reader.readAsText(file);
}

$("scenarioExport").addEventListener("click", exportScenario);
$("scenarioImport").addEventListener("click", () => $("scenarioFile").click());
$("scenarioFile").addEventListener("change", () => {
  if ($("scenarioFile").files.length) importScenario($("scenarioFile").files[0]);
});

/* Any input the coverage request reads makes the displayed grid stale. */
const COVERAGE_INPUTS = new Set([
  "lat", "lon", "band", "freq", "power", "txh", "txg", "rxg", "antenna",
  "panelaz", "clutter", "threshold", "maxrange", "azstep", "rstep", "alts",
  "buildings", "groundwave",
]);
for (const kind of ["input", "change"]) {
  $("panel").addEventListener(kind, (e) => {
    if (COVERAGE_INPUTS.has(e.target.id)) markCoverageStale();
  });
  // any manual edit supersedes the one-level map undo and re-checks the form
  $("panel").addEventListener(kind, clearMapUndo);
  $("panel").addEventListener(kind, refreshRunState);
}

/* Blocks collapse from their title buttons (native keyboard activation). */
for (const title of document.querySelectorAll("#panel .block-title")) {
  title.addEventListener("click", () => {
    const block = title.closest(".block");
    const collapsed = block.classList.toggle("collapsed");
    title.setAttribute("aria-expanded", String(!collapsed));
    saveUiState();
  });
}

init();
