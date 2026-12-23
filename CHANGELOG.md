# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Demo video, screenshot gallery and the recorder tool.
- HF skywave screenshot in the gallery.
- `tools/fetch_dem.py`: downloads Copernicus DEM tiles for a location and
  radius from the public AWS bucket (cache-aware, dry-run).
- `CITATION.cff`: how to cite the tool.
- Excel and PDF export of the coverage report (`--excel`, `--pdf`): the
  workbook mirrors the HTML summary and adds one margin matrix per altitude
  layer; the PDF is the HTML report printed with a headless browser.
- Optional shared-secret API token (`RFGAP_API_TOKEN`): when set, `/api/*`
  requires `Authorization: Bearer <token>`; the UI asks for it once and
  `/api/health` stays open.

### Changed

- Dependency floors raised: fastapi >= 0.168.3, uvicorn >= 0.58.0,
  pydantic >= 2.14.4, scipy >= 1.18.1, rasterio >= 1.5.2.
- Minimum Python is now 3.12 (scipy 1.18 requires it; 3.10 is end-of-life).
- GitHub Actions: actions/checkout v7, actions/setup-python v7.

## [0.1.0] - 2026-12-21

First public release: a working prototype across all phases.

### Added

- **Diffraction** (ITU-R P.526): knife-edge J(v), Deygout, Bullington and
  double-edge methods, earth curvature, obstruction profile type.
- **Link budget**: power, antenna gains and patterns (isotropic, monopole,
  panel, dipole with NVIS lobe, custom grid), polarization mismatch,
  bandwidth/noise figure/SNR, ground and air targets, margin and status.
- **Statistical losses**: ITU-R P.2108 terrestrial clutter, P.2109 building
  entry loss, P.833 vegetation attenuation.
- **HF propagation**: ITU-R P.368 ground wave (flat-earth and residue-series
  branches, ported from the NTIA LFMF reference implementation); multi-hop
  skywave prior with secant-law MUF, D-layer absorption, ground reflections,
  skip zone and best-frequency planning.
- **Ionosphere**: CCIR/URSI foF2 map loading and sunspot blending (REDMAP),
  geographic synthesis (VERSY), local-time variation (VIRTIM), Jensen-Cain
  geomagnetic field (MAGFIN) and Rawer dip angle (MAGVAR).
- **Terrain and surface**: Copernicus GLO-30 DEM tile cache, OSM building
  height rasters (Overpass builder), polygon rasterisation and terrain merge.
- **Coverage**: azimuth x range x altitude grids with streaming progress,
  gap extraction (annular sectors and component polygons with holes),
  sector summaries, polar plot and a self-contained HTML/SVG report.
- **Web UI**: MapLibre 3-D map, draggable markers, cell hover/inspect,
  altitude-layer animation, path profile with edge list, HF frequency plan
  chart, inline validation errors, stale-result marking, undo, exports
  (margin CSV, gap GeoJSON, profile CSV/PNG), scenario persistence
  (localStorage + URL hash), cancel, keyboard shortcuts and a mobile layout.
- **API**: FastAPI service with coverage, streaming coverage, profile and HF
  plan endpoints, work limits and field-level validation.
- **Validation**: NTIA measurement archive parsers, residual generation and
  offset/slope calibration.

### Notes

- Planning-grade models; see `docs/VALIDATION.md` for what is validated and
  what is a documented approximation.
- The ionospheric maps, DEM tiles, OSM data and NTIA archives are not
  bundled.

[Unreleased]: https://github.com/MoistMalone76/rfgap/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/MoistMalone76/rfgap/releases/tag/v0.1.0
