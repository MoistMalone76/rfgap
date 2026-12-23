"""Coverage and gap grid for one antenna base: print a summary and save npz.

Uses the shared Copernicus DEM, an optional building-height npz, the link
budget, an antenna pattern and optional P.2108 clutter.  Examples:

  python tools\\gap_grid.py --lat 3.139 --lon 101.687 --band vhf \
      --buildings data\\osm_buildings_kl.npz --max-range 15

  python tools\\gap_grid.py --band hf --frequency-mhz 7 --clutter-p 50
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.antenna import AntennaPattern  # noqa: E402
from rfgap.clutter import in_frequency_range  # noqa: E402
from rfgap.coverage import STATUS_LABELS, build_coverage  # noqa: E402
from rfgap.dem import Ground  # noqa: E402
from rfgap.gaps import gap_components_to_geojson  # noqa: E402
from rfgap.hf import groundwave_constants  # noqa: E402
from rfgap.link import RadioLink  # noqa: E402
from rfgap.surface import load_height_npz  # noqa: E402

BANDS = {"hf": 7.0, "vhf": 127.0, "uhf": 300.0}


def parse_args():
    ap = argparse.ArgumentParser(
        description="Azimuth x range x altitude coverage and gap grid",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--lat", type=float, default=3.139)
    ap.add_argument("--lon", type=float, default=101.687)
    ap.add_argument("--band", choices=sorted(BANDS), default="vhf")
    ap.add_argument("--frequency-mhz", type=float, default=None,
                    help="override the band's nominal frequency")
    ap.add_argument("--power-w", type=float, default=25.0)
    ap.add_argument("--tx-height-m", type=float, default=15.0)
    ap.add_argument("--antenna", choices=("omni", "monopole", "panel"),
                    default="omni")
    ap.add_argument("--antenna-gain-dbi", type=float, default=2.0)
    ap.add_argument("--panel-azimuth", type=float, default=90.0)
    ap.add_argument("--max-range-km", type=float, default=15.0)
    ap.add_argument("--az-step-deg", type=float, default=5.0)
    ap.add_argument("--range-step-km", type=float, default=1.0)
    ap.add_argument("--altitudes-m", default="2,300,3000,10000")
    ap.add_argument("--dem-step-m", type=float, default=120.0)
    ap.add_argument("--clutter-p", type=float, default=None,
                    help="P.2108 clutter percentage (e.g. 50); off by default")
    ap.add_argument("--groundwave", action="store_true",
                    help="add HF ground-wave loss (P.368 method, <= 30 MHz)")
    ap.add_argument("--gap-threshold-db", type=float, default=0.0)
    ap.add_argument("--method",
                    choices=("deygout", "bullington", "two_edge"),
                    default="deygout")
    ap.add_argument("--buildings", type=Path,
                    default=ROOT / "data" / "osm_buildings_kl.npz")
    ap.add_argument("--out", type=Path,
                    default=ROOT / "data" / "gap_grid_kl.npz")
    ap.add_argument("--geojson", type=Path,
                    default=ROOT / "data" / "gap_grid_kl.geojson")
    ap.add_argument("--report", type=Path,
                    default=ROOT / "data" / "coverage_report_kl.html",
                    help="self-contained HTML report (empty string to skip)")
    ap.add_argument("--excel", type=Path, default=None,
                    help="optional .xlsx export of the report")
    ap.add_argument("--pdf", type=Path, default=None,
                    help="optional .pdf export (needs Chrome or Edge)")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    freq = args.frequency_mhz or BANDS[args.band]
    alts = tuple(float(x) for x in args.altitudes_m.split(",") if x.strip())

    if args.antenna == "monopole":
        antenna = AntennaPattern("monopole", gain_dbi=args.antenna_gain_dbi,
                                 name="monopole")
    elif args.antenna == "panel":
        antenna = AntennaPattern("panel", gain_dbi=args.antenna_gain_dbi + 10.0,
                                 azimuth_deg=args.panel_azimuth,
                                 h_beamwidth_deg=60.0, v_beamwidth_deg=20.0,
                                 front_to_back_db=25.0, name="panel")
    else:
        antenna = AntennaPattern("isotropic", gain_dbi=args.antenna_gain_dbi,
                                 name="omni")

    link = RadioLink(id="grid", name="gap grid", frequency_mhz=freq,
                     tx_power_w=args.power_w, tx_height_m=args.tx_height_m,
                     tx_antenna=antenna)

    ground = Ground()
    if not ground.available:
        print(f"no DEM tiles in {ground.dir}", file=sys.stderr)
        return 1
    buildings = (load_height_npz(args.buildings)
                 if args.buildings.is_file() else None)

    gw = groundwave_constants(freq) if args.groundwave else None
    t0 = time.perf_counter()
    res = build_coverage(
        args.lat, args.lon, link, ground,
        buildings=buildings, max_range_km=args.max_range_km,
        azimuth_step_deg=args.az_step_deg,
        range_step_km=args.range_step_km, altitudes_m=alts,
        dem_step_m=args.dem_step_m, clutter_p=args.clutter_p,
        gap_threshold_db=args.gap_threshold_db, method=args.method,
        groundwave=gw)
    dt = time.perf_counter() - t0

    print(f"base {args.lat:.4f}, {args.lon:.4f}, ground "
          f"{res.tx_alt_m - link.tx_height_m:.0f} m + antenna "
          f"{link.tx_height_m:.0f} m")
    print(f"{args.band.upper()} {freq:.0f} MHz, {args.power_w:.0f} W, "
          f"{args.antenna} antenna {antenna.gain_dbi:.0f} dBi, "
          f"clutter p={args.clutter_p}, threshold "
          f"{args.gap_threshold_db:.0f} dB")
    if args.groundwave and gw is None:
        print("note: ground wave is only valid up to 30 MHz; skipped")
    if args.clutter_p is not None and not in_frequency_range(freq / 1000.0):
        print("note: P.2108 is validated for 0.5-67 GHz; this frequency is "
              "an extrapolation")
    if buildings is not None:
        print(f"buildings {args.buildings.name}, max "
              f"{buildings.heights_m.max():.0f} m")
    print(f"grid {res.margin_db.shape} in {dt:.1f} s")
    print()
    header = (f"{'alt m':>7}{'assessed':>10}{'gap cells':>11}"
              f"{'gap %':>8}{'covered %':>11}")
    print(header)
    print("-" * len(header))
    for row in res.gap_fraction():
        print(f"{row['height_m']:>7.0f}{row['assessed_cells']:>10d}"
              f"{row['gap_cells']:>11d}"
              f"{100 * row['gap_fraction']:>8.1f}"
              f"{100 * row['covered_fraction']:>11.1f}")
    print()
    print(f"sectors at {res.altitudes_m[0]:.0f} m:")
    hdr2 = f"{'sector':>7}{'mean dB':>9}{'min dB':>8}{'gap %':>8}"
    print(hdr2)
    print("-" * len(hdr2))
    for row in res.sector_summary(0):
        mean = "-" if row["mean_margin_db"] is None else f"{row['mean_margin_db']:.1f}"
        worst = "-" if row["min_margin_db"] is None else f"{row['min_margin_db']:.1f}"
        gap = "-" if row["gap_fraction"] is None else f"{100 * row['gap_fraction']:.0f}"
        print(f"{row['sector']:>7}{mean:>9}{worst:>8}{gap:>8}")
    print()
    for note in res.notes:
        print("note:", note)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.out, lat=res.lat, lon=res.lon,
                        tx_alt_m=res.tx_alt_m,
                        azimuths_deg=res.azimuths_deg,
                        ranges_km=res.ranges_km,
                        altitudes_m=res.altitudes_m,
                        margin_db=res.margin_db, status=res.status,
                        gap_threshold_db=res.gap_threshold_db)
    print(f"saved {args.out}")
    js = gap_components_to_geojson(res)
    args.geojson.parent.mkdir(parents=True, exist_ok=True)
    args.geojson.write_text(json.dumps(js, indent=1), encoding="utf-8")
    print(f"saved {args.geojson} ({len(js['features'])} gap polygons)")
    title = f"rfgap coverage - {args.band.upper()} {freq:.0f} MHz"
    meta = {"band": f"{args.band.upper()} {freq:.0f} MHz",
            "power": f"{args.power_w:.0f} W",
            "antenna": args.antenna}
    if args.report and str(args.report) != ".":
        from rfgap.report import write_coverage_report
        path = write_coverage_report(res, args.report, title=title, meta=meta)
        print(f"saved {path}")
    if args.excel:
        from rfgap.report import write_coverage_excel
        try:
            path = write_coverage_excel(res, args.excel, title=title, meta=meta)
        except RuntimeError as exc:
            print(f"excel export failed: {exc}", file=sys.stderr)
        else:
            print(f"saved {path}")
    if args.pdf:
        from rfgap.report import write_coverage_pdf
        try:
            path = write_coverage_pdf(res, args.pdf, title=title, meta=meta)
        except RuntimeError as exc:
            print(f"pdf export failed: {exc}", file=sys.stderr)
        else:
            print(f"saved {path}")
    labels = ", ".join(f"{k}={v}" for k, v in STATUS_LABELS.items())
    print(f"status codes: {labels}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
