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
- Dialog semantics and a focus trap for the profile modal.
- `pip-audit` and `bandit` installed and clean; Dependabot and CodeQL enabled;
  branch ruleset protecting `main` from force pushes and deletion.
- Published: public repo, v0.1.0 release, CI green, demo video, screenshot
  gallery.
- DEM downloader (`tools/fetch_dem.py`): pulls the 1-degree Copernicus tiles
  for a lat/lon and radius from the public AWS bucket, skips cached tiles,
  dry-run and confirmation for large areas; tested and documented.

## Still open, ranked by value

1. **Pattern or shape encoding for the coverage bands.** Amber/yellow/green
   are hard to separate with deuteranopia; gaps already have an outline, the
   polar plot has none. `[ux/ax]` (M) evidence: `marginExpression`,
   `drawPolar` in `web/app.js`.
2. **Make `tools/record_demo.py` portable.** It hard-codes the Windows Segoe
   UI font path and a user-specific temp directory, so it only runs on this
   machine. `[bugs]` (S)
3. **Refresh `docs/GITHUB_SETUP.md`.** It still says the repository has no
   commit and was never pushed; the runbook should reflect that it is live.
   `[docs]` (S)
4. **Triage the six open Dependabot PRs and the board.** All board cards are
   in Todo and the dependency PRs sit unmerged; `CHANGELOG.md` [Unreleased]
   also says "Nothing yet" although the demo and gallery landed after v0.1.0.
   `[progress]` (S)
5. **Optional token auth before any non-localhost hosting.** The API has no
   authentication and serves DEM/data files. `[security]` (M)
6. **Excel/PDF export of the coverage report.** HTML only today. `[reporting]`
   (M)
7. **Drop or automate the static tests badge.** A shields.io number in the
   README goes stale silently; either remove it or update it from CI.
   `[meta]` (S)
8. **Full P.533 skywave engine.** Replace the documented prior with the real
   field-strength method. `[hf]` (L)
9. **`CITATION.cff`** if you want the tool citable. `[meta]` (S)

The highest value for the least effort is likely 1, 2 and 3.
