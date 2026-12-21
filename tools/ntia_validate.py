"""Validate the engine against NTIA measured VHF/UHF path data.

Reads a downloaded NTIA archive (phase_1.zip or low_ant.zip), matches each
measured path across the pars/path/data/pfl files, runs the diffraction
engine over the measured terrain profile and writes the residual
(measured excess loss minus predicted excess loss) as
``dist_km,loss_db`` rows ready for tools/calibrate.py.

Both sides are excess loss over free space, so antenna gains cancel.

Examples:
  python tools\\ntia_validate.py --set MT --out data\\ntia_residuals_mt.csv
  python tools\\ntia_validate.py --set MT,OH,PL --out data\\ntia_residuals.csv
  python tools\\calibrate.py data\\ntia_residuals_mt.csv --out data\\calibration_ntia.json
"""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.diffraction import K_STANDARD, Profile, diffraction_loss_db  # noqa: E402
from rfgap.ntia import (  # noqa: E402
    is_measurement,
    parse_data,
    parse_pars,
    parse_path,
    parse_pfl,
    pfl_name,
    resample_profile,
)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zip", type=Path,
                    default=ROOT / "data" / "ntia" / "phase_1.zip")
    ap.add_argument("--set", default="MT",
                    help="comma separated measurement sets (MT, OH, PL)")
    ap.add_argument("--step-m", type=float, default=100.0,
                    help="resampling step of the terrain profile")
    ap.add_argument("--k", type=float, default=K_STANDARD)
    ap.add_argument("--method", choices=("deygout", "bullington"),
                    default="deygout")
    ap.add_argument("--frequency-max-mhz", type=float, default=None,
                    help="skip columns above this frequency")
    ap.add_argument("--out", type=Path,
                    default=ROOT / "data" / "ntia_residuals.csv")
    args = ap.parse_args()

    if not args.zip.is_file():
        print(f"archive not found: {args.zip}", file=sys.stderr)
        return 1
    rows: list[tuple[float, float, float, str]] = []
    with zipfile.ZipFile(args.zip) as z:
        names = set(z.namelist())
        for set_id in [s.strip().upper() for s in args.set.split(",") if s.strip()]:
            area = set_id.lower()
            pref = f"phase_1/{area}"
            pars = parse_pars(z.read(f"{pref}pars.txt").decode("utf-8", "ignore"))
            paths = parse_path(z.read(f"{pref}path.txt").decode("utf-8", "ignore"))
            data = parse_data(z.read(f"{pref}data.txt").decode("utf-8", "ignore"))
            used = 0
            for path_id, values in data.items():
                try:
                    member = f"phase_1/{area}_pfl/{pfl_name(path_id)}"
                except ValueError:
                    continue
                if member not in names:
                    continue
                profile = parse_pfl(z.read(member).decode("utf-8", "ignore"))
                elevations, step = resample_profile(profile, args.step_m)
                distance_km = float(profile.distances_km[-1])
                for column, measured in values.items():
                    if not is_measurement(measured):
                        continue
                    prm = pars.get(column)
                    if prm is None:
                        continue
                    if (args.frequency_max_mhz is not None
                            and prm.frequency_mhz > args.frequency_max_mhz):
                        continue
                    tx_alt = float(elevations[0]) + prm.tx_height_m
                    rx_alt = float(elevations[-1]) + prm.rx_height_m
                    prof = Profile(elevations, step, tx_alt, rx_alt,
                                   prm.frequency_mhz, args.k)
                    predicted = diffraction_loss_db(
                        prof, args.method).excess_loss_db
                    rows.append((distance_km, float(measured) - predicted,
                                 prm.frequency_mhz, path_id))
                    used += 1
            print(f"{set_id}: {used} measured paths matched")

    if not rows:
        print("nothing matched - check the archive and set ids", file=sys.stderr)
        return 1
    dist = np.array([r[0] for r in rows])
    residual = np.array([r[1] for r in rows])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        fh.write("dist_km,loss_db,frequency_mhz,path_id\n")
        for d, r, f, pid in rows:
            fh.write(f"{d:.3f},{r:.2f},{f:.3f},{pid}\n")
    q1, q3 = np.percentile(residual, [25, 75])
    print()
    print(f"{len(rows)} comparisons")
    print(f"median residual  {np.median(residual):+.2f} dB")
    print(f"IQR              {q1:+.2f} .. {q3:+.2f} dB")
    print(f"RMSE             {float(np.sqrt(np.mean(residual ** 2))):.2f} dB")
    print(f"written {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
