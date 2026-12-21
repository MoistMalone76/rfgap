# Publishing on GitHub

Everything in the repository is ready for the upload; this page is the
runbook. Nothing here has been executed - the repository has not been pushed
anywhere.

## 0. Before you push

1. **License**: `LICENSE` is MIT with "rfgap contributors" as the holder.
   Replace that with your name or organisation if you want. The ported
   material is compatible with MIT - see `THIRD_PARTY_NOTICES.md`.
2. **Data**: `data/` is git-ignored (DEM tiles, OSM rasters, NTIA archives,
   generated grids). Do not add it: see `THIRD_PARTY_NOTICES.md` for licence
   reasons and `docs/INSTALL.md` for how users generate it.
3. **Screenshots**: `docs/screenshots/` is committed and referenced by the
   README.

## 1. Create the local repository

The repository is initialized (`git init -b main`) and every file is staged, but there is **no commit yet**: no git identity is configured on this machine. Set one and commit:

```powershell
git config user.name  "MoistMalone76"
git config user.email "MoistMalone76@users.noreply.github.com"
git commit -m "rfgap 0.1.0: RF coverage and terrain gap analysis"
```

## 2. Create the GitHub repository and push

```powershell
gh repo create rfgap --public --source . --remote origin --push
```

or create it in the web UI and then:

```powershell
git remote add origin https://github.com/MoistMalone76/rfgap.git
git push -u origin main
```

## 3. Describe the repository

- **About**: "RF coverage and terrain gap analysis for HF/VHF/UHF links, with a 3-D map UI."
- **Topics**:
  `radio-propagation`, `rf-coverage`, `terrain-analysis`, `hf`, `vhf`, `uhf`,
  `itu-r`, `maplibre`, `fastapi`, `python`, `geospatial`, `copernicus-dem`,
  `link-budget`, `skywave`, `ground-wave`

## 4. Release page

```powershell
gh release create v0.1.0 --title "rfgap v0.1.0" `
    --notes-file docs/RELEASE_NOTES_v0.1.0.md
```

GitHub attaches the source zip/tar automatically. Screenshots can be dragged
into the release notes in the web UI if you want them inline.

## 5. Project board

```powershell
gh project create --owner @me --title "rfgap roadmap"
```

Then, with the project number it returns:

```powershell
Import-Csv docs\board.csv | ForEach-Object {
    gh project item-create <number> --owner @me --title $_.Title --body $_.Labels
}
```

Set the Status field for each item in the project UI (Backlog/Ready/...);
GitHub does not import status from CSV. `docs/PROJECT_BOARD.md` has the same
cards in readable form.

## 6. Repository settings worth enabling

- **Actions**: the `tests` workflow in `.github/workflows/tests.yml` runs on
  every push; UI browser tests skip on runners without a browser.
- **Issues**: templates are in `.github/ISSUE_TEMPLATE/`.
- **Security**: enable private vulnerability reporting (see `SECURITY.md`).
- **Pages**: optional - the HTML coverage reports are static files and can be
  published from a `gh-pages` branch or `/docs`.

## 7. Suggested release checklist

- [ ] license holder confirmed
- [ ] `python -m unittest discover -s tests` green locally
- [ ] screenshots refreshed (online basemap)
- [ ] README links resolve
- [ ] release notes reviewed
- [ ] board created and cards triaged
