"""One-path text profile: terrain, line of sight and the loss budget.

Examples:
  python tools\\profile.py --bearing 90 --range-km 8
  python tools\\profile.py --lat1 3.151 --lon1 101.700 --target-height-m 3000
  python tools\\profile.py --frequency-mhz 7 --groundwave --clutter-p 50
  python tools\\profile.py --csv out\\profile.csv
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.antenna import AntennaPattern  # noqa: E402
from rfgap.calibration import Calibration  # noqa: E402
from rfgap.dem import Ground  # noqa: E402
from rfgap.diffraction import K_STANDARD, Profile  # noqa: E402
from rfgap.geo import bearing_deg, great_circle, haversine_km, offset_latlon  # noqa: E402
from rfgap.hf import MultiHopSkywave, groundwave_constants  # noqa: E402
from rfgap.link import RadioLink, analyse_link  # noqa: E402
from rfgap.render import ascii_profile  # noqa: E402
from rfgap.surface import load_height_npz, merge_surface  # noqa: E402


def parse_args():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lat", type=float, default=3.139)
    ap.add_argument("--lon", type=float, default=101.687)
    ap.add_argument("--lat1", type=float, help="target latitude")
    ap.add_argument("--lon1", type=float, help="target longitude")
    ap.add_argument("--bearing", type=float, help="target bearing (deg) instead of lat1/lon1")
    ap.add_argument("--range-km", type=float, help="target range (km) with --bearing")
    ap.add_argument("--frequency-mhz", type=float, default=127.0)
    ap.add_argument("--power-w", type=float, default=25.0)
    ap.add_argument("--tx-height-m", type=float, default=15.0)
    ap.add_argument("--tx-gain-dbi", type=float, default=2.0)
    ap.add_argument("--rx-gain-dbi", type=float, default=2.0)
    ap.add_argument("--antenna", choices=("omni", "monopole", "panel"),
                    default="omni")
    ap.add_argument("--panel-azimuth-deg", type=float, default=90.0)
    ap.add_argument("--target-height-m", type=float, default=2.0)
    ap.add_argument("--clutter-p", type=float, default=None)
    ap.add_argument("--bel-p", type=float, default=None)
    ap.add_argument("--groundwave", action="store_true")
    ap.add_argument("--skywave", action="store_true",
                    help="add the multi-hop skywave prior (HF)")
    ap.add_argument("--calibration", type=Path, default=None,
                    help="calibration JSON from tools/calibrate.py")
    ap.add_argument("--buildings", type=Path,
                    default=ROOT / "data" / "osm_buildings_kl.npz")
    ap.add_argument("--no-buildings", action="store_true")
    ap.add_argument("--step-m", type=float, default=120.0)
    ap.add_argument("--width", type=int, default=100)
    ap.add_argument("--height", type=int, default=16)
    ap.add_argument("--csv", type=Path, help="write dist,terrain,surface,los rows")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    if args.lat1 is not None and args.lon1 is not None:
        lat1, lon1 = args.lat1, args.lon1
    elif args.bearing is not None and args.range_km is not None:
        lat1, lon1 = offset_latlon(args.lat, args.lon, args.bearing, args.range_km)
    else:
        print("give --lat1/--lon1 or --bearing with --range-km", file=sys.stderr)
        return 2

    ground = Ground()
    if not ground.available:
        print(f"no DEM tiles in {ground.dir}", file=sys.stderr)
        return 1
    if not ground.has_cover(args.lat, args.lon):
        print(f"no DEM tile covers the base at {args.lat:.4f}, {args.lon:.4f}",
              file=sys.stderr)
        return 1

    dist_km = haversine_km(args.lat, args.lon, lat1, lon1)
    if dist_km < 0.05:
        print("path is too short", file=sys.stderr)
        return 2
    n = max(2, int(math.ceil(dist_km * 1000.0 / args.step_m)) + 1)
    lats, lons = great_circle(args.lat, args.lon, lat1, lon1, n)
    terrain = np.asarray(ground.elevations(lats, lons), dtype=float)
    if np.isnan(terrain).any():
        print("the path leaves the DEM coverage", file=sys.stderr)
        return 1

    building_note = "bare DEM"
    building = np.zeros(n)
    if not args.no_buildings and args.buildings.is_file():
        raster = load_height_npz(args.buildings)
        building = np.asarray(raster.sample(lats, lons), dtype=float)
        building_note = f"buildings from {args.buildings.name}"
    surface = merge_surface(terrain, building)

    step = dist_km * 1000.0 / (n - 1)
    tx_alt = float(terrain[0]) + args.tx_height_m
    rx_alt = float(terrain[-1]) + args.target_height_m
    profile = Profile(surface, step, tx_alt, rx_alt, args.frequency_mhz,
                      K_STANDARD)
    az = bearing_deg(args.lat, args.lon, lat1, lon1)
    el = math.degrees(math.atan2(rx_alt - tx_alt, dist_km * 1000.0))

    if args.antenna == "panel":
        antenna = AntennaPattern("panel", gain_dbi=args.tx_gain_dbi + 10.0,
                                 azimuth_deg=args.panel_azimuth_deg,
                                 h_beamwidth_deg=60.0, v_beamwidth_deg=20.0,
                                 front_to_back_db=25.0)
    else:
        kind = "isotropic" if args.antenna == "omni" else args.antenna
        antenna = AntennaPattern(kind, gain_dbi=args.tx_gain_dbi)
    link = RadioLink(id="cli", name="cli", frequency_mhz=args.frequency_mhz,
                     tx_power_w=args.power_w, tx_height_m=args.tx_height_m,
                     tx_gain_dbi=args.tx_gain_dbi,
                     rx_gain_dbi=args.rx_gain_dbi, tx_antenna=antenna)
    gw = groundwave_constants(args.frequency_mhz) if args.groundwave else None
    # P.2108 assumes a terminal low in the clutter: same 10 m cap as the API.
    clutter = (args.clutter_p
               if args.clutter_p is not None and args.target_height_m <= 10.0
               else None)
    res = analyse_link(profile, link, clutter_p=clutter,
                       bel_p=args.bel_p,
                       groundwave=gw,
                       skywave=(MultiHopSkywave()
                                if args.skywave else None),
                       calibration_db=(Calibration.load(args.calibration)
                                       .loss_db(dist_km)
                                       if args.calibration else 0.0),
                       azimuth_deg=az, elevation_deg=el)

    d_km = np.linspace(0.0, dist_km, n)
    print(f"path {args.lat:.4f}, {args.lon:.4f} -> {lat1:.4f}, {lon1:.4f}")
    print(f"{dist_km:.2f} km, bearing {az:.1f} deg, elevation {el:.2f} deg")
    print(f"{args.frequency_mhz:.1f} MHz, {args.power_w:.0f} W, "
          f"antenna {args.tx_height_m:.0f} m + ground {terrain[0]:.0f} m, "
          f"target {args.target_height_m:.0f} m")
    print(f"surface: {building_note}")
    print()
    print(ascii_profile(d_km, surface, profile.los_m(), width=args.width,
                        height=args.height,
                        edges=[e.index for e in res.edges],
                        tx_alt_m=tx_alt, rx_alt_m=rx_alt))
    print()
    if res.edges:
        for i, e in enumerate(res.edges):
            print(f"edge S{i + 1}: {e.index * step / 1000.0:.2f} km, "
                  f"v = {e.v:.2f}, {e.loss_db:.1f} dB")
    else:
        print("no diffracting edges on this path")
    print()
    rows = [
        ("free space", res.fspl_db),
        ("diffraction", res.diffraction_loss_db),
        ("clutter", res.clutter_loss_db),
        ("building entry", res.bel_loss_db),
        ("ground wave", res.groundwave_loss_db),
        ("skywave", res.skywave_loss_db if res.skywave_loss_db is not None else 0.0),
        ("calibration", res.calibration_db),
        ("total loss", res.total_loss_db),
    ]
    for label, value in rows:
        print(f"  {label:<15}{value:>8.1f} dB")
    if args.skywave and res.skywave_loss_db is None:
        print("  skywave not assessed (skip zone or above the MUF)")
    if args.groundwave and gw is None:
        print("note: ground wave is only valid up to 30 MHz; skipped")
    if args.clutter_p is not None and clutter is None:
        print("note: clutter skipped - P.2108 assumes a terminal low in the "
              "clutter (target above 10 m)")
    if not res.diffraction_in_total:
        print("note: skywave path - terrain diffraction is not in the total")
    print(f"  {'margin':<15}{res.margin_db:>8.1f} dB   {res.status}")
    print()
    print("note: terrain is the 30 m Copernicus DEM (planning-grade); "
          "k = 4/3 atmosphere")

    if args.csv is not None:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        header = "dist_km,terrain_m,surface_m,los_m"
        np.savetxt(args.csv, np.column_stack(
            [d_km, terrain, surface, profile.los_m()]),
            delimiter=",", header=header, comments="", fmt="%.3f")
        print(f"csv written to {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
