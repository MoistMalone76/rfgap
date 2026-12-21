"""Parsers for the NTIA legacy VHF/UHF propagation measurements.

The archives (https://its.ntia.gov/data/legacy-radio-propagation-data)
hold, per measurement set, fixed-width text files:

* ``..pars``  - one row per measurement column: frequency (MHz),
  polarization, receiving/transmitting antenna heights (m), gains,
  transmitter power (dBm) and the maximum observable basic loss (dB);
* ``..path``  - path id, terminal coordinates and distance (km);
* ``..data``  - measured attenuation relative to free space ("excess path
  loss", dB) per path and column; blank = no measurement and values of
  500 or more mean "unobservable, 500 + the computed maximum";
* ``.._pfl/`` - terrain profiles, named ``LLLAA P rr.pfl`` (nominal length,
  area code, site code), with the terminal coordinates, a TX/RX order flag
  and irregularly spaced (distance km, ground height m) samples.

These are the raw files; nothing here invents values.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

UNOBSERVABLE_BASE = 500.0


@dataclass(frozen=True)
class NtiaParams:
    name: str
    frequency_mhz: float
    polarization: str
    rx_height_m: float
    tx_height_m: float
    max_basic_loss_db: float


@dataclass(frozen=True)
class NtiaPath:
    path_id: str
    tx_lat: float
    tx_lon: float
    rx_lat: float
    rx_lon: float
    distance_km: float


@dataclass(frozen=True)
class NtiaProfile:
    tx_lat: float
    tx_lon: float
    rx_lat: float
    rx_lon: float
    distances_km: np.ndarray
    heights_m: np.ndarray
    tx_first: bool


def _lon(value: float) -> float:
    """The archive stores west longitudes as 360 - |lon| (e.g. 254.74)."""
    return value - 360.0 if value > 180.0 else value


def parse_pars(text: str) -> dict[str, NtiaParams]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("empty parameters file")
    out: dict[str, NtiaParams] = {}
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 9 or not parts[0]:
            continue
        name = parts[0]
        try:
            out[name] = NtiaParams(
                name=name,
                frequency_mhz=float(parts[1]),
                polarization=parts[2],
                rx_height_m=float(parts[3]),
                tx_height_m=float(parts[4]),
                max_basic_loss_db=float(parts[8]),
            )
        except ValueError:
            continue
    if not out:
        raise ValueError("no parameter rows parsed")
    return out


def parse_path(text: str) -> dict[str, NtiaPath]:
    out: dict[str, NtiaPath] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 6 or parts[0].upper() == "PATH":
            continue
        try:
            out[parts[0]] = NtiaPath(
                path_id=parts[0],
                tx_lat=float(parts[1]), tx_lon=_lon(float(parts[2])),
                rx_lat=float(parts[3]), rx_lon=_lon(float(parts[4])),
                distance_km=float(parts[5]))
        except ValueError:
            continue
    if not out:
        raise ValueError("no paths parsed")
    return out


def _column_slices(separator: str) -> list[tuple[int, int]]:
    spans = []
    i = 0
    while i < len(separator):
        if separator[i] != " ":
            start = i
            while i < len(separator) and separator[i] != " ":
                i += 1
            spans.append((start, i))
        else:
            i += 1
    return spans


def parse_data(text: str) -> dict[str, dict[str, float | None]]:
    lines = text.splitlines()
    header_idx = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if header_idx is None:
        raise ValueError("empty data file")
    if header_idx + 1 >= len(lines):
        raise ValueError("data file has no separator line")
    columns = lines[header_idx].split()[1:]
    spans = _column_slices(lines[header_idx + 1])
    if len(spans) != len(columns) + 1:
        raise ValueError("header and separator disagree")
    out: dict[str, dict[str, float | None]] = {}
    for line in lines[header_idx + 2:]:
        if not line.strip():
            continue
        path_id = line[spans[0][0]:spans[0][1]].strip()
        if not path_id:
            continue
        row: dict[str, float | None] = {}
        for (start, end), name in zip(spans[1:], columns):
            cell = line[start:end].strip() if start < len(line) else ""
            if not cell:
                row[name] = None
                continue
            try:
                row[name] = float(cell)
            except ValueError:
                row[name] = None
        out[path_id] = row
    if not out:
        raise ValueError("no data rows parsed")
    return out


def is_measurement(value: float | None) -> bool:
    """A real value: present and not an "unobservable" 500 + max marker."""
    return value is not None and value < UNOBSERVABLE_BASE


def parse_pfl(text: str) -> NtiaProfile:
    tx = rx = None
    tx_first = True
    samples: list[tuple[float, float]] = []
    in_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("TX CNTRY"):
            parts = stripped.split()
            tx = (float(parts[3]), _lon(float(parts[4])))
        elif stripped.startswith("RX CNTRY"):
            parts = stripped.split()
            rx = (float(parts[3]), _lon(float(parts[4])))
        elif stripped.startswith("First Point"):
            tx_first = stripped.upper().endswith("T")
        elif stripped.startswith("----"):
            in_table = True
        elif in_table and stripped:
            parts = stripped.split()
            if len(parts) != 2:
                continue
            try:
                samples.append((float(parts[0]), float(parts[1])))
            except ValueError:
                continue
    if tx is None or rx is None:
        raise ValueError("profile lacks terminal coordinates")
    if len(samples) < 2:
        raise ValueError("profile has fewer than two samples")
    d = np.array([s[0] for s in samples], dtype=float)
    z = np.array([s[1] for s in samples], dtype=float)
    if np.any(np.diff(d) <= 0):
        raise ValueError("profile distances are not increasing")
    return NtiaProfile(tx_lat=tx[0], tx_lon=tx[1], rx_lat=rx[0], rx_lon=rx[1],
                       distances_km=d, heights_m=z, tx_first=tx_first)


def pfl_name(path_id: str) -> str:
    """``MT-20-P21`` -> ``020mtp21.pfl`` (the archive's naming rule)."""
    parts = path_id.split("-")
    if len(parts) != 3:
        raise ValueError(f"unexpected path id {path_id!r}")
    area, length, code = parts
    return f"{int(length):03d}{area.lower()}p{int(code[1:]):02d}.pfl"


def resample_profile(profile: NtiaProfile, step_m: float = 100.0
                     ) -> tuple[np.ndarray, np.ndarray]:
    """Constant-step (elevations m, step m) from the irregular samples."""
    if step_m <= 0:
        raise ValueError("step must be positive")
    d_m = profile.distances_km * 1000.0
    n = max(2, int(math.floor(d_m[-1] / step_m)) + 1)
    s = np.arange(n) * step_m
    z = np.interp(s, d_m, profile.heights_m)
    if not profile.tx_first:
        z = z[::-1]
    return z, step_m
