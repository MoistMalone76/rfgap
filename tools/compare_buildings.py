"""Compare one link at one site with and without explicit building heights.

Uses the shared Copernicus DEM cache (adsim) and an optional building-height
npz from tools/build_osm_heights.py.  Prints the diffraction loss, receiver
margin and status for a ground (2 m) and an air (3 km) target, each on the
bare DEM and with the building layer merged in.

Note: Copernicus GLO-30 is a DSM, so buildings are already partly in the
DEM.  The building layer adds finer footprints and heights, which makes the
"with buildings" case an upper bound rather than a strict correction.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.dem import Ground  # noqa: E402
from rfgap.geo import great_circle, haversine_km  # noqa: E402
from rfgap.link import RadioLink, Target, analyse_link, profile_for_target  # noqa: E402
from rfgap.surface import load_height_npz, merge_surface  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lat", type=float, default=3.139)
    ap.add_argument("--lon", type=float, default=101.687)
    ap.add_argument("--target-lat", type=float, default=None)
    ap.add_argument("--target-lon", type=float, default=None)
    ap.add_argument("--buildings", type=Path,
                    default=ROOT / "data" / "osm_buildings_kl.npz")
    ap.add_argument("--frequency-mhz", type=float, default=127.0)
    ap.add_argument("--power-w", type=float, default=25.0)
    ap.add_argument("--tx-height-m", type=float, default=15.0)
    ap.add_argument("--step-m", type=float, default=120.0)
    args = ap.parse_args()

    lat0, lon0 = args.lat, args.lon
    lat1 = args.target_lat if args.target_lat is not None else lat0 + 0.04
    lon1 = args.target_lon if args.target_lon is not None else lon0 + 0.02
    dist_km = haversine_km(lat0, lon0, lat1, lon1)
    n = max(2, int(np.ceil(dist_km * 1000.0 / args.step_m)) + 1)
    lats, lons = great_circle(lat0, lon0, lat1, lon1, n)

    ground = Ground()
    if not ground.available:
        print(f"no DEM tiles in {ground.dir}", file=sys.stderr)
        return 1
    terrain = ground.elevations(lats, lons)
    if np.isnan(terrain).any():
        bad = int(np.isnan(terrain).sum())
        print(f"{bad} profile samples have no DEM tile in {ground.dir}",
              file=sys.stderr)
        return 1

    if args.buildings.is_file():
        raster = load_height_npz(args.buildings)
        building = raster.sample(lats, lons)
        src = f"buildings from {args.buildings.name}"
    else:
        building = np.zeros(n)
        src = "no building raster (DEM only)"

    link = RadioLink(id="cmp", name="comparison",
                     frequency_mhz=args.frequency_mhz,
                     tx_power_w=args.power_w,
                     tx_height_m=args.tx_height_m)
    step = dist_km * 1000.0 / (n - 1)
    tx_ground = float(terrain[0])

    print(f"site {lat0:.4f}, {lon0:.4f} -> {lat1:.4f}, {lon1:.4f} "
          f"({dist_km:.1f} km), {args.frequency_mhz:.0f} MHz, "
          f"{args.power_w:.0f} W, tx {args.tx_height_m:.0f} m")
    print(f"{src}; max building height on path "
          f"{building.max():.1f} m over {int((building > 0).sum())} samples")
    print()
    header = f"{'surface':<16}{'target':<10}{'diff dB':>8}{'margin dB':>11}{'status':>10}"
    print(header)
    print("-" * len(header))
    for label, surface in (("DEM only", terrain),
                           ("DEM+buildings", merge_surface(terrain, building))):
        for target in (Target("ground", 2.0), Target("air", 3000.0)):
            profile = profile_for_target(surface, step, tx_ground, link,
                                         target)
            res = analyse_link(profile, link)
            print(f"{label:<16}{target.kind + ' ' + str(int(target.height_m)) + 'm':<10}"
                  f"{res.diffraction_loss_db:>8.1f}{res.margin_db:>11.1f}"
                  f"{res.status:>10}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
