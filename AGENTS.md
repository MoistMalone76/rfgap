# rfgap - agent notes

The project root is **this folder** (`C:\Projects\Radar\rfgap`), not a parent
directory. Work here.

## Rules

- The engine (`rfgap/`) is the single source of truth. The browser (`web/`) is
  a view: no propagation formulas in JavaScript.
- Run the full suite before claiming a change works:
  `python -m unittest discover -s tests` (about two minutes; browser UI tests
  need Chrome/Edge and `websockets`).
- Never commit `data/` - DEM tiles, OSM rasters, NTIA archives and generated
  grids are local (see `.gitignore` and `docs/INSTALL.md`).
- Models are planning-grade: label approximations and out-of-band use in
  docstrings, notes and `docs/VALIDATION.md`.
- For interface work use the `ux-review` skill (WCAG 2.2 AA, no colour-only
  meaning, progress + cancel for long operations).
- Keep documentation in sync: `README.md`, `docs/`, `PLAN.md` and the test
  count when it changes.
- The local server:
  `python -m uvicorn rfgap.api.server:app --host 127.0.0.1 --port 8078`.
