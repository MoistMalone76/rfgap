"""Great-circle geometry for profiles.

Vendored from adsim's profile helpers (``adsim/radio.py``) so rfgap stays a
separate package without importing adsim at runtime.
"""
from __future__ import annotations

import math

import numpy as np

R_EARTH_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2 +
         math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2.0 * R_EARTH_KM * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def great_circle(lat1: float, lon1: float, lat2: float, lon2: float,
                 n: int) -> tuple[np.ndarray, np.ndarray]:
    """*n* points (inclusive) along the great circle from point 1 to 2."""
    if n < 2:
        raise ValueError("n must be >= 2")
    fracs = np.linspace(0.0, 1.0, n)
    p1, l1 = math.radians(lat1), math.radians(lon1)
    p2, l2 = math.radians(lat2), math.radians(lon2)
    dp, dl = p2 - p1, l2 - l1
    a = (math.sin(dp / 2) ** 2 +
         math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    delta = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    if delta < 1e-12:
        return np.full(n, lat1), np.full(n, lon1)
    A = np.sin((1.0 - fracs) * delta) / math.sin(delta)
    B = np.sin(fracs * delta) / math.sin(delta)
    x = A * math.cos(p1) * math.cos(l1) + B * math.cos(p2) * math.cos(l2)
    y = A * math.cos(p1) * math.sin(l1) + B * math.cos(p2) * math.sin(l2)
    z = A * math.sin(p1) + B * math.sin(p2)
    phi = np.arctan2(z, np.sqrt(x * x + y * y))
    lam = np.arctan2(y, x)
    return np.degrees(phi), np.degrees(lam)


def offset_latlon(lat: float, lon: float, bearing_deg, distance_km):
    """Local flat-earth offset: the approximation the coverage rays use.

    Bearing 0 is north, 90 east.  Scalars or arrays in, matching shapes out.
    Accurate to a few metres over tens of kilometres; not a geodesic.
    """
    m_per_deg_lat = math.radians(1.0) * R_EARTH_KM * 1000.0
    m_per_deg_lon = m_per_deg_lat * math.cos(math.radians(lat))
    a = np.radians(np.asarray(bearing_deg, dtype=float))
    d = np.asarray(distance_km, dtype=float) * 1000.0
    north = d * np.cos(a)
    east = d * np.sin(a)
    out_lat = lat + north / m_per_deg_lat
    out_lon = lon + east / m_per_deg_lon
    if np.ndim(out_lat) == 0:
        return float(out_lat), float(out_lon)
    return out_lat, out_lon


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing from point 1 to point 2, degrees clockwise from north."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = (math.cos(p1) * math.sin(p2) -
         math.sin(p1) * math.cos(p2) * math.cos(dl))
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def horizon_km(h1_m: float, h2_m: float, k: float = 4.0 / 3.0) -> float:
    """Radio horizon (km) between two antenna heights at effective radius k."""
    a_m = R_EARTH_KM * 1000.0
    return (math.sqrt(2.0 * k * a_m * max(h1_m, 0.0)) +
            math.sqrt(2.0 * k * a_m * max(h2_m, 0.0))) / 1000.0
