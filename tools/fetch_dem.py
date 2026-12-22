"""Fetch Copernicus GLO-30 DEM tiles for an area from the public AWS bucket.

The rfgap engine reads 1-degree Copernicus GeoTIFFs from a local directory
(``RFGAP_DEM_DIR``, a sibling adsim cache, or ``data/dem``).  This tool
downloads the tiles covering a lat/lon and radius from the public
``s3://copernicus-dem-30m`` bucket (no login, no key), skipping tiles that are
already on disk, so a fresh install can get its first real coverage run
without hunting for files.

Examples:
  python tools\\fetch_dem.py --lat 3.139 --lon 101.687 --radius-km 50
  python tools\\fetch_dem.py --lat 3.139 --lon 101.687 --radius-km 50 --dry-run

Each 1-degree tile is about 44 MB; a 50 km radius is a few tiles.  Large
areas need ``--yes``.
"""
from __future__ import annotations

import argparse
import math
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.dem import default_dem_dir  # noqa: E402

BUCKET = "https://copernicus-dem-30m.s3.amazonaws.com"
PREFIX = "Copernicus_DSM_COG_10"  # the GLO-30 1-degree product in this bucket
KM_PER_DEG = 111.195
USER_AGENT = "rfgap-fetch-dem/0.1"
CONFIRM_ABOVE = 4  # tiles


def tile_name(lat: int, lon: int) -> str:
    """Bucket object name of the 1-degree tile containing (lat, lon)."""
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{PREFIX}_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


def tile_url(lat: int, lon: int) -> str:
    name = tile_name(lat, lon)
    return f"{BUCKET}/{name}/{name}.tif"


def tile_range(lat: float, lon: float, radius_km: float) -> list[tuple[int, int]]:
    """Integer (lat, lon) tiles touched by a radius around a point."""
    if radius_km < 0:
        raise ValueError("radius must be >= 0")
    dlat = radius_km / KM_PER_DEG
    dlon = radius_km / (KM_PER_DEG * max(math.cos(math.radians(lat)), 1e-6))
    lats = range(math.floor(lat - dlat), math.floor(lat + dlat) + 1)
    lons = range(math.floor(lon - dlon), math.floor(lon + dlon) + 1)
    return [(la, lo) for la in lats for lo in lons]


def plan_tiles(out_dir: Path, tiles: list[tuple[int, int]]
               ) -> tuple[list[Path], list[tuple[int, int]]]:
    """(existing files, tiles still to download) for a destination dir."""
    existing, missing = [], []
    for lat, lon in tiles:
        target = out_dir / f"{tile_name(lat, lon)}.tif"
        if target.is_file():
            existing.append(target)
        else:
            missing.append((lat, lon))
    return existing, missing


def _is_tiff(path: Path) -> bool:
    with path.open("rb") as fh:
        magic = fh.read(4)
    return magic in (b"II*\x00", b"MM\x00*")


def fetch_tile(url: str, target: Path, timeout: float = 180.0) -> int:
    """Download one tile atomically; returns the number of bytes written."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    # The URL is https on the fixed public S3 bucket (see tile_url).
    with urllib.request.urlopen(req, timeout=timeout) as response:  # nosec B310
        total = int(response.headers.get("Content-Length") or 0)
        part = target.with_suffix(target.suffix + ".part")
        written = 0
        with part.open("wb") as fh:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
                written += len(chunk)
    if total and written != total:
        part.unlink(missing_ok=True)
        raise OSError(f"short download ({written} of {total} bytes)")
    if not _is_tiff(part):
        part.unlink(missing_ok=True)
        raise OSError("downloaded file is not a TIFF")
    part.replace(target)
    return written


def parse_args():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lat", type=float, default=3.139)
    ap.add_argument("--lon", type=float, default=101.687)
    ap.add_argument("--radius-km", type=float, default=50.0,
                    help="half-size of the area around the point")
    ap.add_argument("--out", type=Path, default=None,
                    help="DEM directory (default: where rfgap looks)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be downloaded")
    ap.add_argument("--yes", action="store_true",
                    help=f"download more than {CONFIRM_ABOVE} tiles without asking")
    ap.add_argument("--timeout", type=float, default=180.0,
                    help="seconds per tile")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    out_dir = args.out if args.out is not None else default_dem_dir()
    tiles = tile_range(args.lat, args.lon, args.radius_km)
    print(f"area {args.lat:.3f}, {args.lon:.3f} +/- {args.radius_km:g} km "
          f"-> {len(tiles)} tile(s) in {out_dir}")
    existing, missing = plan_tiles(out_dir, tiles)
    for path in existing:
        print(f"have   {path.name}")
    for lat, lon in missing:
        print(f"fetch  {tile_url(lat, lon)}")
    if args.dry_run:
        return 0
    if not missing:
        print("nothing to do")
        return 0
    if len(missing) > CONFIRM_ABOVE and not args.yes:
        print(f"{len(missing)} tiles (~{len(missing) * 44} MB): "
              "rerun with --yes to download them")
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    for lat, lon in missing:
        target = out_dir / f"{tile_name(lat, lon)}.tif"
        try:
            written = fetch_tile(tile_url(lat, lon), target, args.timeout)
            print(f"wrote  {target.name} ({written / 1e6:.1f} MB)")
        except urllib.error.HTTPError as exc:
            failed += 1
            print(f"skip   {tile_name(lat, lon)}: HTTP {exc.code} "
                  "(no tile there, e.g. open ocean)")
        except Exception as exc:  # noqa: BLE001 - report and keep going
            failed += 1
            print(f"fail   {tile_name(lat, lon)}: {exc}")
    print(f"done: {len(missing) - failed} downloaded, {failed} failed, "
          f"{len(existing)} already present")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
