"""Fetch OSM building footprints and write a building-height raster.

Heights: the OSM ``height`` tag, then ``building:levels`` x 3.2 m, then the
default (8 m, about three storeys).  This is a prototype layer: OSM heights
are sparse, so most buildings get the default, and the summary says how
many.  The output is an npz HeightRaster used by compare_buildings.py.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.surface import rasterize_polygons, save_height_npz  # noqa: E402

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
DEFAULT_HEIGHT_M = 8.0
LEVEL_HEIGHT_M = 3.2


def parse_height(tags: dict) -> float | None:
    raw = tags.get("height")
    if raw:
        try:
            return float(str(raw).lower().replace("m", "").strip())
        except ValueError:
            pass
    levels = tags.get("building:levels")
    if levels:
        try:
            return float(levels) * LEVEL_HEIGHT_M
        except ValueError:
            pass
    return None


def fetch_buildings(lat: float, lon: float, radius_m: int) -> list[dict]:
    query = (f"[out:json][timeout:50];"
             f"way[building](around:{radius_m},{lat},{lon});out tags geom;")
    body = urllib.parse.urlencode({"data": query}).encode()
    last: Exception | None = None
    for url in OVERPASS_ENDPOINTS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    url, data=body,
                    headers={"User-Agent": "rfgap-prototype/0.1"})
                # The URLs are the hard-coded https Overpass endpoints, so
                # the urlopen scheme warning does not apply.
                with urllib.request.urlopen(req, timeout=90) as r:  # nosec B310
                    return json.loads(r.read()).get("elements", [])
            except Exception as exc:  # noqa: BLE001 - retry next endpoint
                last = exc
                time.sleep(2.0)
    raise RuntimeError(f"Overpass failed: {last}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lat", type=float, default=3.139, help="centre latitude")
    ap.add_argument("--lon", type=float, default=101.687, help="centre longitude")
    ap.add_argument("--radius", type=int, default=500, help="radius in metres")
    ap.add_argument("--resolution-m", type=float, default=20.0)
    ap.add_argument("--default-height", type=float, default=DEFAULT_HEIGHT_M)
    ap.add_argument("--out", type=Path,
                    default=ROOT / "data" / "osm_buildings_kl.npz")
    ap.add_argument("--geojson", type=Path,
                    default=ROOT / "data" / "osm_buildings_kl.geojson")
    args = ap.parse_args()

    elements = fetch_buildings(args.lat, args.lon, args.radius)
    polygons = []
    features = []
    tagged = 0
    for el in elements:
        geom = el.get("geometry") or []
        if len(geom) < 3:
            continue
        ring = [(g["lon"], g["lat"]) for g in geom]
        h = parse_height(el.get("tags", {}))
        if h is not None:
            tagged += 1
        else:
            h = args.default_height
        polygons.append((ring, h))
        closed = ring + [ring[0]]
        features.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [closed]},
            "properties": {"height": round(float(h), 1),
                           "osm_id": el.get("id")},
        })

    dlat = args.radius / 111_320.0
    dlon = args.radius / (111_320.0 * math.cos(math.radians(args.lat)))
    n = max(1, int(math.ceil(2 * args.radius / args.resolution_m)))
    raster = rasterize_polygons(polygons, args.lon - dlon, args.lat - dlat,
                                args.lon + dlon, args.lat + dlat, nx=n, ny=n)
    save_height_npz(args.out, raster)
    args.geojson.parent.mkdir(parents=True, exist_ok=True)
    args.geojson.write_text(json.dumps(
        {"type": "FeatureCollection", "features": features}), encoding="utf-8")
    print(f"{len(polygons)} footprints ({tagged} with height/levels, "
          f"{len(polygons) - tagged} at the {args.default_height:.0f} m default)")
    print(f"grid {n} x {n} at {args.resolution_m:.0f} m, "
          f"max height {raster.heights_m.max():.1f} m")
    print(f"written {args.out}")
    print(f"written {args.geojson}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
