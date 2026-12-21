# Third-party notices

rfgap is MIT-licensed (see `LICENSE`). It reimplements or vendors the
following material; none of it changes the license of the project code, but
the notices should travel with any redistribution.

## MapLibre GL JS (vendored)

- Files: `web/vendor/maplibre-gl.js`, `web/vendor/maplibre-gl.css`
- License: BSD-3-Clause, Copyright MapLibre contributors
- Source: https://github.com/maplibre/maplibre-gl-js

## NTIA LFMF reference implementation (ported)

- File: `rfgap/hf.py` (ground-wave branch)
- Origin: the ITU-R P.368 reference implementation by NTIA/ITS, a work of the
  US Government - not subject to copyright in the United States (public
  domain), with no warranty.
- Source: https://github.com/NTIA/lfmf (ITU-R P.368 package)

## VOACAP / voacapl (ported)

- File: `rfgap/ionosphere.py` (foF2 map handling, VERSY, VIRTIM, MAGFIN,
  MAGVAR)
- Origin: VOACAP, developed by NTIA/ITS, a work of the US Government - not
  subject to copyright in the United States; modifications in the voacapl
  port by J. A. Watson are released under CC0. Two unrelated converter
  programs in that package are GPL-3; their code is not used here.
- The CCIR/URSI ionospheric coefficient maps are ITU data. They are not
  bundled: the loaders read files supplied by the user.

## ITU-R recommendations (references, not code)

ITU-R P.368, P.526, P.533, P.833, P.2108 and P.2109 are used as the technical
references for the propagation models. The recommendation texts themselves
are not included.

## Data (not bundled, fetched or written locally)

- **Copernicus GLO-30 DEM** - (c) ESA / European Union, Copernicus DEM
  licence (free with attribution). Tiles are read from a local cache.
- **OpenStreetMap** building footprints - (c) OpenStreetMap contributors,
  ODbL. `tools/build_osm_heights.py` queries the Overpass API and writes a
  local raster; no OSM-derived data is committed to this repository.
- **NTIA legacy VHF/UHF measurements** - US Government data, downloaded from
  https://its.ntia.gov/data/legacy-radio-propagation-data for validation.

## Basemap and terrain tiles (runtime, online)

- CARTO dark-matter style, (c) CARTO and OpenStreetMap contributors.
- AWS Terrain Tiles (Mapzen terrarium), via the AWS Open Data program.
