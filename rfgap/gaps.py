"""Gap extraction: contiguous gap cells of a coverage grid as GeoJSON.

Each run of gap cells along a ray becomes an annular-sector polygon; runs
with the same range span in consecutive azimuth rows are merged into one
sector.  Cell (i, j) covers azimuth ``az[i] +/- step/2`` and range
``r[j] +/- step/2`` (clipped at 0), so the polygons tile the gap exactly -
no over-coverage from bounding boxes.  Geometry uses the same local
flat-earth offset as the coverage rays.
"""
from __future__ import annotations

import numpy as np

from .coverage import CoverageResult
from .geo import offset_latlon


def gap_runs(mask) -> list[dict]:
    """Contiguous True runs per row: ``{row, start, end}`` (end inclusive)."""
    m = np.asarray(mask, dtype=bool)
    if m.ndim != 2:
        raise ValueError("mask must be 2-D")
    runs: list[dict] = []
    for i, row in enumerate(m):
        idx = np.flatnonzero(row)
        if idx.size == 0:
            continue
        breaks = np.flatnonzero(np.diff(idx) > 1)
        starts = np.r_[idx[0], idx[breaks + 1]]
        ends = np.r_[idx[breaks], idx[-1]]
        for s, e in zip(starts, ends):
            runs.append({"row": int(i), "start": int(s), "end": int(e)})
    return runs


def merge_runs(runs: list[dict]) -> list[dict]:
    """Merge runs with the same column span in consecutive rows."""
    merged: list[dict] = []
    for run in runs:
        last = merged[-1] if merged else None
        if (last is not None and last["start"] == run["start"]
                and last["end"] == run["end"]
                and last["row_end"] == run["row"] - 1):
            last["row_end"] = run["row"]
        else:
            merged.append({"row_start": run["row"], "row_end": run["row"],
                           "start": run["start"], "end": run["end"]})
    return merged


def sector_ring(lat: float, lon: float, az_start: float, az_end: float,
                range_start_km: float, range_end_km: float) -> list[list[float]]:
    """Closed [lon, lat] ring of an annular sector, arcs sampled every 2 deg."""
    if az_end < az_start:
        az_start, az_end = az_end, az_start
    if range_end_km < range_start_km:
        range_start_km, range_end_km = range_end_km, range_start_km
    n = max(3, int(abs(az_end - az_start) / 2.0) + 1)
    inner = np.linspace(az_start, az_end, n)
    outer = np.linspace(az_end, az_start, n)
    lat_in, lon_in = offset_latlon(lat, lon, inner, range_start_km)
    lat_out, lon_out = offset_latlon(lat, lon, outer, range_end_km)
    lats = np.concatenate([lat_in, lat_out, np.atleast_1d(lat_in)[:1]])
    lons = np.concatenate([lon_in, lon_out, np.atleast_1d(lon_in)[:1]])
    return [[round(float(lo), 6), round(float(la), 6)]
            for la, lo in zip(lats, lons)]


def _az_step(result: CoverageResult) -> float:
    az = result.azimuths_deg
    if az.size < 2:
        return 360.0
    return float(az[1] - az[0])


def _range_step(result: CoverageResult) -> float:
    r = result.ranges_km
    if r.size < 2:
        return float(r[0])
    return float(r[1] - r[0])


def gap_polygons(result: CoverageResult,
                 altitude_index: int | None = None) -> list[dict]:
    """Gap sectors with their geometry and attributes.

    With *altitude_index* None every altitude layer is included and each
    polygon carries ``altitude_m``.
    """
    layers = (range(len(result.altitudes_m)) if altitude_index is None
              else [int(altitude_index)])
    mask = result.gap_mask()
    daz = _az_step(result)
    dr = _range_step(result)
    polygons: list[dict] = []
    for layer in layers:
        for m in merge_runs(gap_runs(mask[layer])):
            az0 = float(result.azimuths_deg[m["row_start"]]) - daz / 2.0
            az1 = float(result.azimuths_deg[m["row_end"]]) + daz / 2.0
            r0 = max(float(result.ranges_km[m["start"]]) - dr / 2.0, 0.0)
            r1 = float(result.ranges_km[m["end"]]) + dr / 2.0
            polygons.append({
                "altitude_m": float(result.altitudes_m[layer]),
                "azimuth_start_deg": az0,
                "azimuth_end_deg": az1,
                "range_start_km": r0,
                "range_end_km": r1,
                "ring": sector_ring(result.lat, result.lon, az0, az1, r0, r1),
            })
    return polygons


def gaps_to_geojson(result: CoverageResult,
                    altitude_index: int | None = None) -> dict:
    """GeoJSON FeatureCollection of the gap polygons."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [p["ring"]]},
                "properties": {
                    "altitude_m": p["altitude_m"],
                    "azimuth_start_deg": round(p["azimuth_start_deg"], 2),
                    "azimuth_end_deg": round(p["azimuth_end_deg"], 2),
                    "range_start_km": round(p["range_start_km"], 3),
                    "range_end_km": round(p["range_end_km"], 3),
                },
            }
            for p in gap_polygons(result, altitude_index)
        ],
    }


# --------------------------------------------------------------------------- #
# Connected components
# --------------------------------------------------------------------------- #
def label_components(mask) -> list[list[tuple[int, int]]]:
    """4-connected components of a 2-D mask; the first axis wraps at 360 deg.

    Returns a list of cell lists ``(row, column)``.
    """
    m = np.asarray(mask, dtype=bool)
    if m.ndim != 2:
        raise ValueError("mask must be 2-D")
    n_az, n_r = m.shape
    labels = np.full(m.shape, -1, dtype=int)
    components: list[list[tuple[int, int]]] = []
    for i0 in range(n_az):
        for j0 in range(n_r):
            if not m[i0, j0] or labels[i0, j0] >= 0:
                continue
            label = len(components)
            cells: list[tuple[int, int]] = []
            stack = [(i0, j0)]
            labels[i0, j0] = label
            while stack:
                i, j = stack.pop()
                cells.append((i, j))
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ii = (i + di) % n_az
                    jj = j + dj
                    if 0 <= jj < n_r and m[ii, jj] and labels[ii, jj] < 0:
                        labels[ii, jj] = label
                        stack.append((ii, jj))
            components.append(cells)
    return components


def _boundary_edges(cells: list[tuple[int, int]],
                    n_az: int) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """Directed boundary edges (CCW around cells) of one component."""
    members = set(cells)
    edges = []
    for i, j in cells:
        if j - 1 < 0 or (i, j - 1) not in members:
            edges.append(((i, j), (i + 1, j)))            # bottom
        if ((i + 1) % n_az, j) not in members:
            edges.append(((i + 1, j), (i + 1, j + 1)))    # right
        if (i, j + 1) not in members:
            edges.append(((i + 1, j + 1), (i, j + 1)))    # top
        if ((i - 1) % n_az, j) not in members:
            edges.append(((i, j + 1), (i, j)))            # left
    return edges


def stitch_loops(edges) -> list[list[tuple[int, int]]]:
    """Join directed edges into closed loops (vertex sequences, not closed)."""
    outgoing: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for a, b in edges:
        outgoing.setdefault(a, []).append(b)
    loops = []
    while outgoing:
        start = next(iter(outgoing))
        loop = [start]
        cur = start
        while True:
            ends = outgoing.get(cur)
            if not ends:
                break
            nxt = ends.pop()
            if not ends:
                del outgoing[cur]
            cur = nxt
            if cur == start:
                break
            loop.append(cur)
        loops.append(loop)
    return loops


def _ring_area(ring) -> float:
    a = np.asarray(ring, dtype=float)
    x, y = a[:, 0], a[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def gap_component_polygons(result: CoverageResult,
                           altitude_index: int | None = None) -> list[dict]:
    """Gap polygons from connected components, with holes.

    Each component becomes one polygon: the largest traced loop is the
    outer ring, the others are holes. Cells are grouped with 4-connectivity
    and the azimuth axis wraps at 360 deg, so a gap crossing north stays
    one component (with a zero-width seam at the wrap).
    """
    layers = (range(len(result.altitudes_m)) if altitude_index is None
              else [int(altitude_index)])
    mask = result.gap_mask()
    daz = _az_step(result)
    dr = _range_step(result)
    polygons = []
    for layer in layers:
        for cells in label_components(mask[layer]):
            loops = stitch_loops(_boundary_edges(cells, len(result.azimuths_deg)))
            rings = []
            for loop in loops:
                ring = [_vertex_lonlat(result, i, j, daz, dr) for i, j in loop]
                ring.append(ring[0])
                rings.append(ring)
            rings.sort(key=_ring_area, reverse=True)
            polygons.append({
                "altitude_m": float(result.altitudes_m[layer]),
                "cells": len(cells),
                "rings": rings,
            })
    return polygons


def _vertex_lonlat(result: CoverageResult, i: int, j: int,
                   daz: float, dr: float) -> list[float]:
    az = (i - 0.5) * daz
    r = max(result.ranges_km[0] + (j - 0.5) * dr, 0.0)
    lat, lon = offset_latlon(result.lat, result.lon, az, r)
    return [round(float(lon), 6), round(float(lat), 6)]


def gap_components_to_geojson(result: CoverageResult,
                              altitude_index: int | None = None) -> dict:
    """GeoJSON FeatureCollection of the component polygons (holes kept)."""
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": p["rings"]},
                "properties": {"altitude_m": p["altitude_m"],
                               "cells": p["cells"]},
            }
            for p in gap_component_polygons(result, altitude_index)
        ],
    }
