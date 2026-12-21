# Project board

A GitHub Projects (v2) board for the work after v0.1.0. Create it with
`docs/GITHUB_SETUP.md`; the cards are also in `docs/board.csv`.

Columns: **Backlog -> Ready -> In progress -> In review -> Done**

## Done (v0.1.0)

| Card | Labels |
|---|---|
| Engine: diffraction, link budget, antenna patterns | engine |
| Coverage grid, gap polygons and HTML report | engine |
| HF ground wave (P.368) and skywave prior | hf |
| FastAPI service and MapLibre UI | ui |
| Browser UI test harness | testing |
| REST API validation and grid work limits | api |
| UX review pass: stale results, N/A display, a11y, exports, undo | ui, ux |

## Ready

| Card | Labels |
|---|---|
| CI workflow running the suite on push | infra |
| Confirm the license and copyright holder | meta |
| Publish v0.1.0 release page | meta |

## Backlog

| Card | Labels |
|---|---|
| Full P.533 skywave engine (port `mufesgan.for`) | hf, research |
| Compare diffraction against the published P.526 worked examples | engine, research |
| Rounded-obstacle diffraction (P.526 §4.2) | engine, research |
| P.833 canopy-scattering (RET) model | engine, research |
| P.2108 §3.3 Earth-space / aeronautical clutter | engine, research |
| Report export to Excel/PDF | reporting |
| Antenna near-field and mutual coupling | antenna, research |
| Refresh screenshots when the basemap CDN is reachable | docs |
| Optional authentication for non-localhost use | api, security |
