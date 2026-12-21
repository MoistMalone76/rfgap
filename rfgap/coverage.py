"""Azimuth x range x altitude coverage and gap grid for one antenna base.

For every ray from the antenna base the terrain (plus optional building
heights) is sampled once, then each range/altitude cell is tested with the
same engine as a single link: diffraction over the full profile, the link
budget, optional antenna patterns and optional P.2108 clutter.

A cell is a *gap* when its receiver margin is below the threshold (0 dB by
default).  Cells beyond the DEM coverage are "not assessed": they are
never covered and never a gap, the rule adsim uses for its masks.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from .diffraction import K_STANDARD, Profile
from .geo import offset_latlon
from .hf import GroundConstants
from .link import RadioLink, analyse_link
from .surface import merge_surface

_SECTOR_8 = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

STATUS_LABELS = {0: "no_link", 1: "marginal", 2: "solid"}


@dataclass
class CoverageResult:
    """Coverage grid: ``margin_db[altitude, azimuth, range]`` in dB.

    NaN means the cell was not assessed (no DEM tile on that part of the
    ray, or the range was never reached).
    """

    lat: float
    lon: float
    tx_alt_m: float
    azimuths_deg: np.ndarray
    ranges_km: np.ndarray
    altitudes_m: np.ndarray
    margin_db: np.ndarray
    status: np.ndarray
    gap_threshold_db: float
    notes: list[str] = field(default_factory=list)

    @property
    def assessed(self) -> np.ndarray:
        return ~np.isnan(self.margin_db)

    def gap_mask(self) -> np.ndarray:
        """True where the margin is below the threshold (assessed cells only)."""
        return self.assessed & (self.margin_db < self.gap_threshold_db)

    def gap_fraction(self) -> list[dict]:
        """Gap and coverage fractions per altitude layer."""
        gap = self.gap_mask()
        ok = self.assessed
        rows = []
        for i, h in enumerate(self.altitudes_m):
            n_ok = int(ok[i].sum())
            n_gap = int(gap[i].sum())
            rows.append({
                "height_m": float(h),
                "assessed_cells": n_ok,
                "gap_cells": n_gap,
                "gap_fraction": (n_gap / n_ok) if n_ok else float("nan"),
                "covered_fraction": ((n_ok - n_gap) / n_ok) if n_ok else float("nan"),
            })
        return rows

    def sector_summary(self, altitude_index: int = 0,
                       sectors: int = 8) -> list[dict]:
        """Mean/min margin and gap fraction per compass sector, one layer."""
        m = self.margin_db[altitude_index]
        width = 360.0 / sectors
        rows = []
        for s in range(sectors):
            lo, hi = s * width, (s + 1) * width
            mask = (self.azimuths_deg >= lo) & (self.azimuths_deg < hi)
            if not mask.any():
                continue
            cell = m[mask]
            ok = ~np.isnan(cell)
            label = _SECTOR_8[s] if sectors == 8 else f"{lo:.0f}-{hi:.0f}"
            rows.append({
                "sector": label,
                "azimuths": int(mask.sum()),
                "mean_margin_db": round(float(np.nanmean(cell)), 1)
                if ok.any() else None,
                "min_margin_db": round(float(np.nanmin(cell)), 1)
                if ok.any() else None,
                "gap_fraction": round(float((cell[ok] < self.gap_threshold_db).mean()), 3)
                if ok.any() else None,
            })
        return rows

    def to_dict(self) -> dict:
        return {
            "base": {"lat": self.lat, "lon": self.lon,
                     "alt_m": round(self.tx_alt_m, 1)},
            "azimuths_deg": [round(float(a), 2) for a in self.azimuths_deg],
            "ranges_km": [round(float(r), 3) for r in self.ranges_km],
            "altitudes_m": [float(h) for h in self.altitudes_m],
            "gap_threshold_db": self.gap_threshold_db,
            "gap_fraction": self.gap_fraction(),
            "sectors": self.sector_summary(0),
            "margin_db": np.where(np.isnan(self.margin_db), None,
                                  np.round(self.margin_db, 1)).tolist(),
            "notes": list(self.notes),
        }


def build_coverage(lat: float, lon: float, link: RadioLink, ground, *,
                   buildings=None, max_range_km: float = 20.0,
                   azimuth_step_deg: float = 5.0,
                   range_step_km: float = 1.0,
                   altitudes_m=(2.0, 300.0, 3000.0, 10_000.0),
                   dem_step_m: float = 120.0, k: float | None = K_STANDARD,
                   clutter_p: float | None = None,
                   clutter_max_altitude_m: float = 10.0,
                   gap_threshold_db: float = 0.0,
                   method: str = "deygout", max_edges: int = 3,
                   building_mode: str = "agl",
                   groundwave: GroundConstants | None = None,
                   progress: Callable[[int, int], None] | None = None
                   ) -> CoverageResult:
    """Coverage and gap grid around one antenna base.

    *ground* is a :class:`rfgap.dem.Ground` (or any object with
    ``elevation`` and ``elevations``); *buildings* is an optional
    :class:`rfgap.surface.HeightRaster` merged into the surface.
    *clutter_p* applies the P.2108 terrestrial clutter loss to target
    altitudes at or below *clutter_max_altitude_m* (the model assumes a
    terminal low in the clutter).  *groundwave* adds the HF ground-wave
    loss (P.368 method, valid to 30 MHz).  *progress*, when given, is
    called as ``progress(azimuths_done, azimuths_total)`` after each ray,
    so a long grid can be streamed to a caller.
    """
    if azimuth_step_deg <= 0 or range_step_km <= 0 or dem_step_m <= 0:
        raise ValueError("step sizes must be positive")
    if max_range_km <= 0:
        raise ValueError("max_range_km must be positive")
    alts = np.asarray(sorted(float(h) for h in altitudes_m))
    if alts.size == 0 or alts[0] < 0:
        raise ValueError("altitudes_m must be a non-empty list of >= 0")

    tx_ground = ground.elevation(lat, lon)
    if tx_ground is None:
        raise ValueError(f"no DEM tile covers the base at {lat:.4f}, {lon:.4f}")
    tx_alt = float(tx_ground) + link.tx_height_m

    n_az = max(1, int(round(360.0 / azimuth_step_deg)))
    az_step = 360.0 / n_az
    azimuths = np.arange(n_az, dtype=float) * az_step
    ranges = np.arange(range_step_km, max_range_km + 1e-9, range_step_km)
    if ranges.size == 0:
        raise ValueError("range_step_km is larger than max_range_km")

    ds_km = dem_step_m / 1000.0
    n_ray = int(math.ceil(max_range_km / ds_km)) + 1
    s_km = np.arange(n_ray, dtype=float) * ds_km

    n_alt = alts.size
    n_r = ranges.size
    margin = np.full((n_alt, n_az, n_r), np.nan)
    status = np.zeros((n_alt, n_az, n_r), dtype=np.uint8)
    dem_limited = 0

    for i, az in enumerate(azimuths):
        la, lo = offset_latlon(lat, lon, float(az), s_km)
        z = np.asarray(ground.elevations(la, lo), dtype=float)
        good = ~np.isnan(z)
        if not good.any():
            dem_limited += 1
            if progress is not None:
                progress(i + 1, n_az)
            continue
        if not good.all():
            first_bad = int(np.argmax(~good))
            ray_limit_km = float(s_km[first_bad])
            dem_limited += 1
        else:
            ray_limit_km = None
        terrain = np.where(good, z, 0.0)
        surface = terrain
        if buildings is not None:
            surface = merge_surface(surface, buildings.sample(la, lo),
                                    mode=building_mode)

        for j, r in enumerate(ranges):
            if ray_limit_km is not None and r >= ray_limit_km:
                continue
            idx = int(round(r / ds_km))
            idx = min(max(idx, 1), n_ray - 1)
            elevations = surface[:idx + 1]
            for a_i, h in enumerate(alts):
                rx_alt = float(terrain[idx]) + float(h)
                profile = Profile(elevations, dem_step_m, tx_alt, rx_alt,
                                  link.frequency_mhz, k)
                elevation_deg = math.degrees(
                    math.atan2(rx_alt - tx_alt, r * 1000.0))
                cp = (clutter_p
                      if clutter_p is not None and h <= clutter_max_altitude_m
                      else None)
                res = analyse_link(profile, link, method, max_edges,
                                   clutter_p=cp, azimuth_deg=float(az),
                                   elevation_deg=elevation_deg,
                                   groundwave=groundwave)
                margin[a_i, i, j] = res.margin_db
                status[a_i, i, j] = (2 if res.status == "solid"
                                     else 1 if res.status == "marginal" else 0)
        if progress is not None:
            progress(i + 1, n_az)

    notes = [
        "method: radial profiles from the base, full diffraction per cell "
        f"({method}); gap = margin < {gap_threshold_db:.1f} dB",
        f"{n_az} azimuths x {n_r} ranges x {n_alt} altitudes, "
        f"DEM step {dem_step_m:.0f} m",
        "buildings merged" if buildings is not None else "bare DEM surface",
    ]
    if clutter_p is not None:
        notes.append(f"P.2108 clutter at p = {clutter_p:.0f}% for altitudes "
                     f"<= {clutter_max_altitude_m:.0f} m")
    if groundwave is not None:
        notes.append("HF ground wave (ITU-R P.368 method) included; "
                     "skywave not assessed")
        if alts[-1] > 100.0:
            notes.append("ground-wave height gain is a low-height "
                         "approximation; air layers above 100 m are indicative")
    if dem_limited:
        notes.append(f"{dem_limited} of {n_az} rays stop at the edge of the "
                     "DEM tiles on disk; those cells are not assessed")

    return CoverageResult(
        lat=lat, lon=lon, tx_alt_m=tx_alt, azimuths_deg=azimuths,
        ranges_km=ranges, altitudes_m=alts, margin_db=margin, status=status,
        gap_threshold_db=gap_threshold_db, notes=notes)
