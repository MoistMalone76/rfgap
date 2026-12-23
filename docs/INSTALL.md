# Installation

rfgap is a Python package with a FastAPI service and a static web UI. It runs
on Windows, Linux and macOS; it was developed on Windows.

## For non-developers (Windows): the short version

1. **Install Python** from https://www.python.org/downloads/ (3.12 or newer).
   In the installer, tick **"Add python.exe to PATH"** before clicking Install.
2. **Download the project**: on the GitHub page press **Code** then
   **Download ZIP**, and unzip it somewhere simple, e.g. `C:\rfgap`.
3. Open the unzipped folder in Explorer, click the address bar, type
   `powershell` and press Enter - a terminal opens in that folder.
4. Copy-paste these two commands, one at a time:

   ```powershell
   python -m pip install -r requirements.txt
   python -m uvicorn rfgap.api.server:app --host 127.0.0.1 --port 8078
   ```

5. Open http://127.0.0.1:8078/ in your browser.
6. To stop it: press **Ctrl+C** in the terminal (or just close the window).

On macOS/Linux the same steps work with `python3`, the Terminal app and
`python3 -m pip install -r requirements.txt`. If Windows asks about a firewall,
allow it for private networks only - the app listens on this computer.

The map needs internet for the basemap; everything else works offline. Real
coverage runs additionally need terrain data - see section 2 below.

## Requirements

| Component | Version | Needed for |
|---|---|---|
| Python | 3.12+ | everything |
| numpy | >= 1.24 | engine |
| scipy | >= 1.10 | HF ground wave |
| rasterio | >= 1.3 | reading Copernicus DEM tiles |
| fastapi, uvicorn, pydantic | current | API and web UI |
| httpx | any | API tests |
| websockets | any | browser UI tests |
| Chrome or Edge | any recent | browser UI tests (optional) |

## 1. Get the code and install the packages

With git (developers):

```powershell
git clone https://github.com/MoistMalone76/rfgap.git rfgap
cd rfgap
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell
# source .venv/bin/activate       # Linux / macOS
python -m pip install -r requirements.txt
```

Without git: **Code -> Download ZIP** on GitHub, unzip it, open a terminal in
the folder and run `python -m pip install -r requirements.txt` (a virtual
environment is optional - it keeps the packages separate from the rest of
your Python installs).

`rasterio` ships wheels for all common platforms; if pip tries to build it,
upgrade pip first (`python -m pip install -U pip`).

## 2. Terrain data (required for real coverage runs)

The engine reads Copernicus GLO-30 DEM tiles - 1 degree GeoTIFFs named like
`Copernicus_DSM_COG_30_N03_00_E101_00_DEM.tif` - from a local directory. There
is no downloader in the repo; tiles come from the Copernicus DEM distribution
(free, attribution required, see `THIRD_PARTY_NOTICES.md`). Two common sources:

- **AWS Open Data** (easiest, no login): the public bucket
  `s3://copernicus-dem-30m`, described at
  https://registry.opendata.aws/copernicus-dem/ - any S3 client or the HTTPS
  listing lets you download the GeoTIFFs.
- **Copernicus Data Space** https://dataspace.copernicus.eu (free account).

You only need the tiles around the places you analyse - one 1-degree tile per
region is enough to start. The project can fetch them for you:

```powershell
python tools\fetch_dem.py --lat 3.139 --lon 101.687 --radius-km 50
python tools\fetch_dem.py --lat 3.139 --lon 101.687 --radius-km 50 --dry-run
```

It downloads from the public AWS bucket (no login or key), skips tiles already
on disk and writes into the same directory the engine reads
(`RFGAP_DEM_DIR` first). Each tile is about 44 MB; large areas need `--yes`.

The directory is resolved in this order:

1. `RFGAP_DEM_DIR` environment variable;
2. a sibling adsim checkout's cache (`../adsim/data/terrain/dem`), if present;
3. `./data/dem`.

For a fresh clone, either put the tiles in `data/dem` or set the variable:

```powershell
$env:RFGAP_DEM_DIR = "D:\terrain\copernicus"
```

Without DEM tiles the API still starts, but coverage and profile requests for
real terrain return 503/404. Most tests use synthetic terrain and still pass.

## 3. Optional data

| What | Where it goes | Used by |
|---|---|---|
| OSM building heights | `data/osm_buildings_kl.npz` (+ `.geojson`) | UI toggle, `tools/gap_grid.py`; build with `python tools\build_osm_heights.py --lat 3.139 --lon 101.687 --radius 1200` (needs internet, Overpass API) |
| NTIA measurement archives | `data/ntia/phase_1.zip`, `low_ant.zip` | `tools/ntia_validate.py`; download from https://its.ntia.gov/data/legacy-radio-propagation-data |
| CCIR/URSI foF2 coefficient files | any directory, passed to the loaders | development of `rfgap/ionosphere.py` only (from the voacapl package) |

For recording the demo video: `python -m pip install imageio imageio-ffmpeg`,
then `python tools\record_demo.py` with the server running.

Nothing under `data/` is committed to the repository (see `.gitignore`).

## 4. Run the app

```powershell
python -m uvicorn rfgap.api.server:app --host 127.0.0.1 --port 8078
```

Open http://127.0.0.1:8078/ . The service binds to localhost by default and has
no authentication - do not expose it on a public interface.

## 5. Run the tests

```powershell
python -m unittest discover -s tests -v
```

- Tests that need the Copernicus DEM are skipped when no tile covers the KL
  test site.
- Browser UI tests are skipped when Chrome/Edge or `websockets` is missing.
  Set `RFGAP_CHROME` to a browser executable if it is not in a standard place.
- The full suite takes about two minutes on a desktop machine.

## Sharing the app on a network (optional token)

By default the server has no authentication and should only listen on
127.0.0.1. Before hosting it for someone else, set a shared token:

```powershell
$env:RFGAP_API_TOKEN = "a long random value"      # the same in every terminal
python -m uvicorn rfgap.api.server:app --host 0.0.0.0 --port 8078
```

Every `/api/*` request then needs `Authorization: Bearer <token>`; the UI
asks for the token once and remembers it in the browser, and `/api/health`
stays open for uptime checks. This is a shared secret, not user accounts -
put it behind HTTPS (a reverse proxy) on an untrusted network.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: rasterio` | install from `requirements.txt`; on Windows use a recent Python with a wheel |
| UI map is dark without labels | the basemap CDN is unreachable: the legend shows an offline note with a retry link. Local DEM terrain still renders. |
| `no DEM tiles in ...` | set `RFGAP_DEM_DIR` or put tiles in `data/dem` |
| UI tests skip | install `websockets` and Chrome/Edge, or set `RFGAP_CHROME` |
| `ground wave is only valid up to 30 MHz` | expected: the ground-wave model is HF-only, it is skipped above 30 MHz |
