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
- Dependabot triage: all 7 PRs merged or applied on main, suite green after
  each; board cards moved to Done where finished; `CHANGELOG.md`
  [Unreleased] updated.
- Colour-independent band encoding (patterns in the map and polar plot).
- `tools/record_demo.py` made portable (font fallback, `tempfile`).
- `docs/GITHUB_SETUP.md` updated to reflect the live repository.

## Still open, ranked by value

1. **Optional token auth before any non-localhost hosting.** The API has no
   authentication and serves DEM/data files. `[security]` (M)
2. **Excel/PDF export of the coverage report.** HTML only today. `[reporting]`
   (M)
3. **Drop or automate the static tests badge.** A shields.io number in the
   README goes stale silently; either remove it or update it from CI.
   `[meta]` (S)
4. **Full P.533 skywave engine.** Replace the documented prior with the real
   field-strength method. `[hf]` (L)
5. **`CITATION.cff`** if you want the tool citable. `[meta]` (S)

The highest value for the least effort is likely 1, 3 and 5.
