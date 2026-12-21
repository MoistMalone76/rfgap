"""Measurement-driven calibration of the link budget.

Field data arrives as a CSV of measured excess loss over the model (or
received power converted to the same units) versus distance for a known
configuration.  The simplest honest calibration is a bias (median
residual) plus an optional slope in dB per decade of distance, fitted by
least squares.  Apply it with ``analyse_link(..., calibration_db=...)``.

No measurement data is bundled: with no CSV, calibration is a no-op and
the losses stay planning-grade priors.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Calibration:
    """Extra loss over the model: offset + slope * log10(distance)."""

    offset_db: float = 0.0
    slope_db_per_decade: float = 0.0

    def loss_db(self, distance_km: float) -> float:
        if distance_km <= 0:
            raise ValueError("distance must be positive")
        return (self.offset_db
                + self.slope_db_per_decade * math.log10(distance_km))

    def to_dict(self) -> dict:
        return {"offset_db": self.offset_db,
                "slope_db_per_decade": self.slope_db_per_decade}

    @classmethod
    def from_dict(cls, d: dict) -> "Calibration":
        return cls(float(d.get("offset_db", 0.0)),
                   float(d.get("slope_db_per_decade", 0.0)))

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: str | Path) -> "Calibration":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def load_measurements(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Read ``dist_km,loss_db`` rows from a CSV.

    ``loss_db`` is the measured loss minus the model's prediction (the
    residual), so a perfect model gives zeros.
    """
    distances, residuals = [], []
    with Path(path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                d = float(row["dist_km"])
                r = float(row["loss_db"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    "CSV needs numeric dist_km and loss_db columns") from exc
            if d <= 0:
                raise ValueError("dist_km must be positive")
            distances.append(d)
            residuals.append(r)
    if not distances:
        raise ValueError("no measurements in the CSV")
    return np.asarray(distances), np.asarray(residuals)


def fit_offset(dist_km, residual_db) -> Calibration:
    """Constant bias: the median residual (robust to outliers)."""
    r = np.asarray(residual_db, dtype=float)
    if r.size == 0:
        raise ValueError("need at least one measurement")
    return Calibration(offset_db=float(np.median(r)))


def fit_offset_slope(dist_km, residual_db) -> Calibration:
    """Least-squares offset and slope per decade of distance."""
    x = np.log10(np.asarray(dist_km, dtype=float))
    y = np.asarray(residual_db, dtype=float)
    if x.size != y.size:
        raise ValueError("distance and residual arrays must match")
    if x.size < 2:
        raise ValueError("need at least two measurements for a slope")
    a = np.vstack([np.ones_like(x), x]).T
    coef, *_ = np.linalg.lstsq(a, y, rcond=None)
    return Calibration(offset_db=float(coef[0]),
                       slope_db_per_decade=float(coef[1]))
