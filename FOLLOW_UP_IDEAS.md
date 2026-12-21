# Follow-up ideas for rfgap

## Already done

- Diffraction, link budget, antenna patterns, clutter, vegetation, HF ground
  wave and the multi-hop skywave prior.
- Coverage grid, gap polygons, HTML report, polar plot, streaming progress
  with cancel.
- Web UI: draggable markers, inspect mode, stale-result marking, N/A display,
  margin/gap/profile exports, URL-shared state, undo, keyboard shortcuts,
  mobile sheet, accessibility pass.
- API validation, grid work limits, thread-safe DEM access, DEM handle cleanup.
- Documentation package, release notes, CI workflow, issue templates,
  project board, validation assets.
- Dialog semantics and a focus trap for the profile modal (role="dialog",
  aria-modal, Tab wraps, focus restored on close).
- `pip-audit` and `bandit` installed and run: no vulnerable requirements; one
  reviewed B310 (`urlopen` on hard-coded https Overpass endpoints) annotated.
- Dependabot configured; CodeQL default setup enabled (code scanning active).

## Still open, ranked by value

1. **Pattern or shape encoding for the coverage bands.** Amber/yellow/green
   are hard to separate with deuteranopia; gaps already have an outline, the
   polar plot has none. `[ux/ax]` (M) evidence: `marginExpression`,
   `drawPolar` in `web/app.js`.
2. **Optional token auth before any non-localhost hosting.** The API has no
   authentication and serves DEM/data files. `[security]` (M)
3. **Excel/PDF export of the coverage report.** HTML only today (PLAN 6.2
   left the workbook format open). `[reporting]` (M)
4. **Full P.533 skywave engine.** Replace the documented prior with the real
   field-strength method. `[hf]` (L)

The highest value for the least effort is likely 1 and 2.
