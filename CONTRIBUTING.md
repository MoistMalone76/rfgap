# Contributing

Thanks for considering a change. rfgap is a small, self-contained Python
project - the bar is a clear change, a test, and a documented model.

## Set up

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The Copernicus DEM and browser are optional for development: tests that need
them skip with a message. See [docs/INSTALL.md](docs/INSTALL.md).

## Ground rules

- **The engine is the source of truth.** The browser only renders what
  `rfgap/` computes - no propagation formulas in `web/app.js`.
- **Label every model.** If a mechanism is an approximation or outside the
  recommendation's frequency range, say so in the docstring, the notes your
  code emits, and `docs/VALIDATION.md`.
- **No silent data.** "Not assessed" (no terrain) must never be presented as
  covered or as a gap.
- **Keep modules importable without the web stack** - only `rfgap/api/`
  imports FastAPI.

## Adding a propagation model

1. Pick (or add) a module in `rfgap/` and reference the exact ITU-R section.
2. Implement it with numpy, validate inputs, and return plain Python floats
   or numpy arrays.
3. Wire it into `link.py` (or `coverage.py` for a grid-level effect) behind
   an explicit argument, defaulting to off.
4. Expose it in `api/server.py` with a Pydantic field and in the UI only if
   it changes a user decision.
5. Add tests with an **independent anchor** (the exact integral, a
   published/reference value, or a hand computation) - not just a smoke test.
6. Update `docs/VALIDATION.md`.

## Style

- Python 3.12+, 4-space indent, `from __future__ import annotations`,
  type hints on public functions, docstrings that say what a number means.
- Prefer clear names and early validation (`ValueError` with the field and
  value) over defensive fallbacks.
- Front-end: plain JS, no build step, keep accessibility intact (labels,
  `aria-live`, focus-visible, reduced motion).

## Pull requests

- One topic per PR, with a short description of the *why*.
- Re-run the full suite; include the count in the PR body.
- UI changes: add or update the browser test when behaviour changes.
- If you touch generated files under `data/`, leave them out of the commit -
  they are git-ignored on purpose.

## Issues

Use the templates (bug report / feature request). For a bug, include the
request that failed, the field and value named in the error, and whether the
DEM was available at the site.
