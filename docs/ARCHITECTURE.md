# Architecture

```
 browser (web/)                     view only: renders engine output
     |
     v  HTTP / NDJSON
 FastAPI service (rfgap/api/server.py)   requests, DEM access, JSON shapes
     |
     v
 engine (rfgap/)                    pure numpy/scipy, no web dependencies
     |
     v
 Copernicus DEM tile cache (rasterio), OSM height rasters (npz)
```

The rule kept from adsim: **the engine is the single source of truth**; the
browser never computes a propagation number. Everything shown in the UI
(except the flat-earth map overlays) comes from a Python result.

## Modules

| Module | Responsibility |
|---|---|
| `rfgap/diffraction.py` | P.526 knife edge, Deygout, Bullington, two-edge, earth curvature, `Profile` |
| `rfgap/link.py` | one-way budget: power, gains, FSPL, diffraction, clutter, BEL, HF paths, `LinkResult` |
| `rfgap/antenna.py` | isotropic/monopole/panel/dipole/custom patterns, polarization mismatch |
| `rfgap/clutter.py` | P.2108 terrestrial clutter, P.2109 building entry loss |
| `rfgap/vegetation.py` | P.833 woodland attenuation |
| `rfgap/hf.py` | P.368 ground wave (flat-earth + residue series), multi-hop skywave prior |
| `rfgap/ionosphere.py` | CCIR/URSI foF2 maps, VERSY, VIRTIM, MAGFIN/MAGVAR |
| `rfgap/geo.py` | great-circle geometry, local offset, bearing, horizon |
| `rfgap/dem.py` | Copernicus tile index, cached rasterio handles (thread-safe) |
| `rfgap/dem_tiles.py` | DEM -> terrarium PNG tiles for the offline map |
| `rfgap/surface.py` | building/canopy height rasters, polygon rasterisation, merge with terrain |
| `rfgap/coverage.py` | azimuth x range x altitude grid, gap fractions, sector summary |
| `rfgap/gaps.py` | gap runs -> sectors, connected components -> polygons with holes |
| `rfgap/report.py` | self-contained HTML/SVG coverage report |
| `rfgap/render.py` | ASCII profile sketch |
| `rfgap/calibration.py` | offset/slope calibration from measurement residuals |
| `rfgap/ntia.py` | parsers for the NTIA legacy measurement archives |
| `rfgap/api/server.py` | FastAPI endpoints, request validation, static UI |

`tools/` are thin CLI wrappers around the same modules; `tests/` mirrors them.

## A coverage run

1. The API validates the request (`GridRequest`), checks the work limit and
   that a DEM tile covers the base (`check_dem`).
2. `build_coverage` samples one radial profile per azimuth at `dem_step_m`,
   merging the optional building raster into the surface.
3. For every range/altitude cell it builds a `Profile` (terrain slice,
   antenna heights, target altitude AGL) and calls `analyse_link`, reusing the
   exact same engine as a single path.
4. Cells beyond the DEM coverage are left `NaN` (not assessed) - never
   counted as covered or as gaps.
5. `CoverageResult` carries `margin_db[altitude, azimuth, range]`, statuses,
   gap fractions and sector summaries; `gaps.py` turns gap cells into
   GeoJSON. `/api/coverage` returns it as JSON, `/api/coverage/stream` as
   NDJSON progress lines followed by the same result.

## A path profile

`great_circle` samples the path, the DEM and building raster are merged into
a surface, and a `Profile` is analysed: diffraction edges, FSPL, then the
optional clutter/BEL/vegetation/ground-wave/skywave terms. Ground wave and
skywave are alternative paths (the lower excess loss is used); when the
skywave path wins, terrain diffraction is reported but excluded from the
total (`LinkResult.diffraction_in_total`).

## Design rules

- Keep modules importable without the web stack (only `api/` imports
  FastAPI).
- The browser is a view: no propagation formulas in `web/app.js`.
- Label every model with its validity: `planning-grade`, frequency ranges,
  skip zones, not-assessed cells.
- New propagation mechanisms get a module, docstring references to the ITU-R
  recommendation and tests with an independent anchor where possible.
- UI state is disposable: results are marked stale when inputs change, and
  "not assessed" is always distinguishable from "gap".

## Extending

- New propagation term: add it to `link.py`'s `analyse_link` (and
  `LinkResult`), then surface it in `api/server.py`'s budget and the UI.
- New band/antenna: `antenna.py` pattern or a preset in `server.py` /
  `web/app.js`.
- New output format: `report.py` follows the same "self-contained file"
  pattern as the HTML report.
- The full P.533 skywave engine plugs into the `SkywaveModel` protocol in
  `hf.py`.
