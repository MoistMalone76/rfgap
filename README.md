# rfgap

**RF coverage and terrain gap analysis for HF, VHF and UHF links - with a 3-D map UI.**

![python](https://img.shields.io/badge/python-3.12%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![tests](https://github.com/MoistMalone76/rfgap/actions/workflows/tests.yml/badge.svg)

rfgap answers one question for a radio link: *from this antenna, where can I
hear and be heard - and where is the gap?* It propagates over real terrain
(Copernicus GLO-30), optionally with building heights, to a ground station or
an air target, and reports the link margin, the gaps and - on HF - the best
frequency.

![Coverage run](docs/screenshots/02-coverage.png)

[Watch the 13 s demo](docs/demo/rfgap-demo.mp4) · [All screenshots](docs/SCREENSHOTS.md)

It is a **planning-grade** tool: every model is an ITU-R recommendation or a
clearly labelled prior, and the results are not survey truth.

## Features

- **Path engine** - one-way link budget (power, antenna gains, patterns,
  polarization), ITU-R P.526 diffraction (knife edge, Deygout, Bullington,
  double edge), earth curvature, P.2108 clutter, P.2109 building entry loss,
  P.833 vegetation loss.
- **HF layer** - P.368 ground wave (flat-earth and residue-series branches,
  matched to the NTIA LFMF reference implementation to 0.05 dB) and a
  documented multi-hop skywave prior with MUF/FOT planning. Not P.533 - see
  [docs/VALIDATION.md](docs/VALIDATION.md).
- **Coverage and gaps** - azimuth x range x altitude grids, gap extraction as
  annular sectors and connected-component polygons with holes, and a
  self-contained HTML report.
- **Terrain and cities** - Copernicus GLO-30 DEM through a local tile cache,
  plus OSM/Overture-style building-height rasters built with the bundled
  Overpass tool.
- **Web UI** - 3-D map, altitude layers with animation, polar plot, hover and
  inspect cell readouts, path-profile chart, HF frequency plan, margin CSV and
  gap GeoJSON export, scenario save/share, streaming progress with cancel,
  keyboard shortcuts and a mobile layout.
- **Measured against reality** - validated on NTIA's legacy VHF/UHF
  measurement archives, with a calibration mechanism.

## Quick start

**Not a developer?** [docs/INSTALL.md](docs/INSTALL.md) has a step-by-step path:
install Python, download the ZIP from GitHub, run two commands, open the
browser.

```powershell
# no git yet? On GitHub: Code -> Download ZIP, unzip, open a terminal there.
git clone https://github.com/MoistMalone76/rfgap.git rfgap
cd rfgap
python -m pip install -r requirements.txt
python -m uvicorn rfgap.api.server:app --host 127.0.0.1 --port 8078
```

Open http://127.0.0.1:8078/ and stop the server with Ctrl+C in the terminal.
To share it on a network, set `RFGAP_API_TOKEN` first - the API then requires
a Bearer token (see [docs/INSTALL.md](docs/INSTALL.md)).

Copernicus DEM tiles are required for real coverage runs (the engine reads
1-degree GeoTIFFs from `RFGAP_DEM_DIR`, a sibling adsim cache, or `data/dem`).
See [docs/INSTALL.md](docs/INSTALL.md) for terrain data, optional building
rasters, NTIA archives and browser-test setup.

Run the tests:

```powershell
python -m unittest discover -s tests -v
```

## Using it

- Click the map (or drag the markers) to set the antenna base and target;
  target height is in metres or feet.
- Pick a band, power, antenna and altitude layers, then **Run coverage**. The
  map and polar plot show margin per cell: green = solid, yellow = marginal,
  orange = gap, hatched grey = *not assessed* (no DEM terrain - not a gap).
- **Run profile** for one path: terrain, line of sight, diffracting edges and
  the full loss budget. **Recommend HF frequency** plans an HF band.
- Exports: margin CSV, gap GeoJSON, profile CSV/PNG, scenario JSON. The
  scenario is also kept in the URL, so a link reproduces the setup.

The same engine is available from the command line and the HTTP API - see
[docs/USAGE.md](docs/USAGE.md).

## Screenshots

| | |
|---|---|
| **Path profile**<br>![Profile](docs/screenshots/03-path-profile.png) | **Not-assessed cells**<br>![Not assessed](docs/screenshots/05-not-assessed.png) |
| **HF frequency plan**<br>![HF plan](docs/screenshots/04-hf-plan.png) | **HF skywave path**<br>![HF skywave](docs/screenshots/06-hf-skywave.png) |

## Project layout

```
rfgap/
  rfgap/                 engine (numpy/scipy) + FastAPI service
    diffraction.py       P.526 geometry and diffraction loss
    link.py              link budget and loss composition
    antenna.py           antenna patterns, polarization
    clutter.py           P.2108 clutter, P.2109 building entry loss
    vegetation.py        P.833 vegetation loss
    hf.py                P.368 ground wave, multi-hop skywave prior
    ionosphere.py        CCIR/URSI foF2 maps, VERSY, VIRTIM, MAGFIN
    coverage.py          azimuth x range x altitude grid
    gaps.py              gap cells -> GeoJSON polygons
    report.py            self-contained HTML/SVG report
    dem.py, dem_tiles.py Copernicus DEM access and map tiles
    surface.py           building-height raster and terrain merge
    geo.py, render.py, calibration.py, ntia.py
    api/server.py        FastAPI service
  web/                   index.html, app.js, style.css, MapLibre vendor
  tools/                 CLI: profile, gap grid, buildings, NTIA validation
                         (fetch_dem downloads terrain tiles)
  tests/                 373 unit and browser tests
  docs/                  install, usage, architecture, validation, release
```

## How it is validated

- P.526 J(v) within 0.5 dB of the exact Fresnel integral; P.368 ground wave
  within 0.05 dB of NTIA LFMF reference values.
- P.2108/P.2109 anchors at 1 GHz; P.833 against its Table 1.
- Ionospheric port cross-checked against a reference voacapl v0.7.7 build.
- 6 975 NTIA measurements: median residual +22.8 dB (diffraction-only is
  optimistic), with a fitted calibration of +13.15 dB offset and
  +5.89 dB/decade slope.

Details and known limits: [docs/VALIDATION.md](docs/VALIDATION.md).

## Documentation

| File | Contents |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | requirements, terrain data, running, troubleshooting |
| [docs/USAGE.md](docs/USAGE.md) | UI walkthrough, CLI tools, API reference |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | layering, module map, data flow |
| [docs/VALIDATION.md](docs/VALIDATION.md) | models, references, known limits |
| [docs/RELEASE_NOTES_v0.1.0.md](docs/RELEASE_NOTES_v0.1.0.md) | release page |
| [docs/PROJECT_BOARD.md](docs/PROJECT_BOARD.md) | roadmap board and cards |
| [docs/GITHUB_SETUP.md](docs/GITHUB_SETUP.md) | publishing runbook |
| [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md) | screenshots and the demo video |
| [PLAN.md](PLAN.md) | development plan and work log |
| [CHANGELOG.md](CHANGELOG.md) | changes per version |

## Data and licences

The code is [MIT licensed](LICENSE). Terrain (Copernicus DEM), OSM-derived
rasters and NTIA measurement archives are **not** bundled - they are fetched
or built locally. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for
attributions and the MapLibre BSD-3 notice.

## Status

v0.1.0 - a working prototype across all phases. Open work is tracked in
[PLAN.md](PLAN.md) and on the roadmap board: the full P.533 skywave method,
rounded-obstacle diffraction, and P.833 canopy scattering are the main
remaining modelling gaps.
