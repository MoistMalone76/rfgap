"""Fit a calibration from measurement residuals and save it as JSON.

The CSV needs ``dist_km,loss_db`` rows, where loss_db is the measured loss
minus the model prediction at that distance.  With no measurements this
tool cannot calibrate anything - the model stays a planning-grade prior.

Examples:
  python tools\\calibrate.py measurements.csv --out data\\calibration.json
  python tools\\calibrate.py measurements.csv --constant
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rfgap.calibration import (  # noqa: E402
    fit_offset,
    fit_offset_slope,
    load_measurements,
)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path, help="dist_km,loss_db measurements")
    ap.add_argument("--out", type=Path, default=None,
                    help="write the calibration JSON here")
    ap.add_argument("--constant", action="store_true",
                    help="fit a constant offset only (no distance slope)")
    args = ap.parse_args()

    distances, residuals = load_measurements(args.csv)
    cal = (fit_offset(distances, residuals) if args.constant
           else fit_offset_slope(distances, residuals))
    print(f"{distances.size} measurements, "
          f"{distances.min():.1f}-{distances.max():.1f} km")
    print(f"median residual     {float(np.median(residuals)):+.2f} dB")
    print(f"offset              {cal.offset_db:+.2f} dB")
    print(f"slope               {cal.slope_db_per_decade:+.2f} dB/decade")
    if args.out is not None:
        print(f"saved {cal.save(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
