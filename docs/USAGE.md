# Usage

Three ways in: the web UI, the CLI tools and the HTTP API. All three call the
same engine in `rfgap/`.

## Web UI

Start the service (see [INSTALL.md](INSTALL.md)) and open
http://127.0.0.1:8078/ .

### First run in four steps

1. Click anywhere on the map (or keep the Kuala Lumpur default) to place the
   antenna.
2. Leave the defaults (VHF 127 MHz, 25 W) and press **Run coverage**.
3. Watch the progress bar, then read the gap table and the polar plot on the
   left; switch **Altitude layer** to compare heights.
4. Press **Run profile** to see the path to the target in detail; close it
   with Escape.

### Place the antenna base and the target

- **Click the map** to place the antenna base (default mode), or switch the
  mode to "click sets target". Shift-click always sets the target.
- Both **markers can be dragged**; the inputs update and an "Undo map change"
  button reverts the last click or drag.
- Latitude/longitude are in decimal degrees. Antenna height is **AGL** (above
  ground), not terrain elevation - the terrain height is shown next to the
  base coordinates.
- The target is given as **bearing/range** from the base, with its height in
  metres and feet. A height of a few metres is a ground station; 3 000 m and
  more is an air target.

### Link and grid

- **Band** presets (HF 7 MHz, VHF 127 MHz, UHF 300 MHz) only set the
  frequency; any frequency can be typed.
- **Clutter (%)** applies ITU-R P.2108 statistical clutter; leave it blank to
  disable. It is only applied to targets at or below 10 m.
- **Gap threshold** is the margin below which a cell counts as a gap (0 dB =
  no link margin).
- **HF ground wave / HF skywave** are only enabled on HF. The skywave option
  is available for path profiles (the gap grid is ground-wave only).
- **Coverage grid**: max range, azimuth step, range step and the altitude
  layers. The link-budget estimate suggests a max range; the run is blocked
  (with an inline hint) if the grid would exceed the server's work limit.

### Results

- **Run coverage** streams progress azimuth by azimuth (Cancel stops the
  request). The map fits the coverage extent and shows the selected altitude
  layer: green = solid, yellow = marginal, orange = gap, faint grey = not
  assessed.
- The polar plot and the tables use the same colour bands; hatched cells and
  the **N/A** column mean "no DEM terrain here - neither gap nor covered".
- Use the **Altitude layer** select (or Play) to switch/animate layers.
- **margin CSV** exports the selected layer's margin grid; **gap GeoJSON**
  exports the gap polygons.
- Changing any input that a run depends on marks the displayed result
  **stale** instead of silently keeping it.

### Path profile

- **Run profile** (or Ctrl+Shift+Enter) draws the terrain, line of sight,
  diffracting edges and the loss budget. Edges are numbered S1, S2... and
  listed under the chart.
- **CSV** exports the profile points; **PNG** the chart.
- Close with Close, Escape or a click on the backdrop.

### HF planning

On an HF band, "Recommend HF frequency" sweeps 2-30 MHz and shows the usable
range, MUF/FOT, best frequency and a loss-vs-frequency chart.

### Shortcuts and persistence

| Key | Action |
|---|---|
| Ctrl+Enter | run coverage |
| Ctrl+Shift+Enter | run profile |
| Escape | close the profile |

The current scenario is kept in `localStorage` and mirrored into the URL hash,
so a reload restores it and the URL can be shared. **Export/Upload scenario**
saves or loads the same JSON as a file.

## CLI tools

All tools print a summary and take `--help`.

```powershell
# coverage grid: prints gap fractions and sectors, writes npz/geojson/report
# (--excel and --pdf also export the report; the PDF needs Chrome or Edge)
python tools\gap_grid.py --lat 3.139 --lon 101.687 --band vhf `
    --buildings data\osm_buildings_kl.npz --max-range-km 15 --clutter-p 50 `
    --excel out\coverage.xlsx --pdf out\coverage.pdf

# one path: ASCII sketch, edges, budget, optional CSV
python tools\profile.py --bearing 90 --range-km 8 --frequency-mhz 7 `
    --groundwave --skywave --csv out\profile.csv

# the same path with and without building heights
python tools\compare_buildings.py --target-lat 3.13104 --target-lon 101.68841

# fit a calibration from measurement residuals
python tools\calibrate.py data\ntia_residuals_mt.csv --out data\calibration.json

# measured NTIA archive -> residuals for the calibration
python tools\ntia_validate.py --set MT --out data\ntia_residuals_mt.csv

# OSM footprints -> building-height raster
python tools\build_osm_heights.py --lat 3.139 --lon 101.687 --radius 1200
```

## HTTP API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness and DEM tile count |
| GET | `/api/config` | sites, bands, antennas and limits for the UI |
| GET | `/api/elevation?lat=&lon=` | ground height at one point |
| GET | `/api/buildings` | building footprints (GeoJSON) |
| GET | `/api/dem/{z}/{x}/{y}.png` | terrarium DEM tile for the 3-D map |
| POST | `/api/estimate_range` | free-space range and radio horizon |
| POST | `/api/coverage` | azimuth x range x altitude grid |
| POST | `/api/coverage/stream` | the same grid as NDJSON progress + result |
| POST | `/api/profile` | one path with its loss breakdown |
| POST | `/api/hf_plan` | HF frequency plan for a path |

Minimal example:

```powershell
curl -s http://127.0.0.1:8078/api/health
```

```json
{
  "lat": 3.139, "lon": 101.687, "frequency_mhz": 127.0, "power_w": 25.0,
  "tx_height_m": 15.0, "antenna": "omni", "max_range_km": 5.0,
  "azimuth_step_deg": 45.0, "range_step_km": 1.0,
  "altitudes_m": [2.0, 3000.0]
}
```

post that to `/api/coverage` and you get `margin_db[altitude][azimuth][range]`
(degrees, km, dB), gap fractions, sector summaries and gap polygons. Invalid
input returns 422 with the field and value; a base outside the DEM returns
404; no DEM at all returns 503.

`/api/coverage/stream` returns the same result as the last line, with one
`{"type": "progress", "azimuths_done": n, "azimuths_total": m}` line per
azimuth first.
