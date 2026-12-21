"""Manmade (and canopy) heights merged into the terrain surface.

A :class:`HeightRaster` is a regular, north-up lat/lon grid of heights in
metres above ground (or absolute top elevation, depending on the mode used
by :func:`merge_surface`).  Building footprints are rasterised with a
pure-numpy point-in-polygon test, so no GIS library is required.

Data sources for real cities (see PLAN.md): OSM/Overture footprints with
height or levels, national LiDAR DSMs, or CityGML.  The Copernicus DEM is
already a surface model (DSM): adding an explicit building layer on top is
an upper bound, not a double-count-free DTM.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class HeightRaster:
    """Heights (m) on a north-up lat/lon grid; row 0 is the north edge."""

    west: float
    south: float
    east: float
    north: float
    heights_m: np.ndarray

    def __post_init__(self) -> None:
        h = np.asarray(self.heights_m, dtype=float)
        if h.ndim != 2 or h.size == 0:
            raise ValueError("heights_m must be a non-empty 2-D array")
        if self.east <= self.west or self.north <= self.south:
            raise ValueError("east/north must exceed west/south")
        self.heights_m = h

    @property
    def shape(self) -> tuple[int, int]:
        return self.heights_m.shape

    def sample(self, lats, lons):
        """Bilinear height at each point; 0 outside the raster."""
        la, lo = np.broadcast_arrays(np.asarray(lats, dtype=float),
                                    np.asarray(lons, dtype=float))
        h = self.heights_m
        ny, nx = h.shape
        dlat = (self.north - self.south) / (ny - 1) if ny > 1 else 0.0
        dlon = (self.east - self.west) / (nx - 1) if nx > 1 else 0.0
        row = (self.north - la) / dlat if dlat > 0 else np.zeros_like(la)
        col = (lo - self.west) / dlon if dlon > 0 else np.zeros_like(lo)
        inside = ((la >= self.south) & (la <= self.north) &
                  (lo >= self.west) & (lo <= self.east))
        r = np.clip(row, 0.0, ny - 1)
        c = np.clip(col, 0.0, nx - 1)
        r0 = np.floor(r).astype(int)
        c0 = np.floor(c).astype(int)
        r1 = np.minimum(r0 + 1, ny - 1)
        c1 = np.minimum(c0 + 1, nx - 1)
        fr = r - r0
        fc = c - c0
        val = (h[r0, c0] * (1 - fr) * (1 - fc) +
               h[r0, c1] * (1 - fr) * fc +
               h[r1, c0] * fr * (1 - fc) +
               h[r1, c1] * fr * fc)
        out = np.where(inside, val, 0.0)
        return float(out) if out.ndim == 0 else out


def merge_surface(terrain_m, building_m, mode: str = "agl") -> np.ndarray:
    """Merge terrain with building/canopy heights.

    ``mode="agl"``: heights are above ground, so the surface is
    ``terrain + max(building, 0)``.  ``mode="absolute"``: the values are top
    elevations, so the surface is ``max(terrain, building)``.
    """
    t = np.asarray(terrain_m, dtype=float)
    b = np.asarray(building_m, dtype=float)
    if t.shape != b.shape:
        raise ValueError("terrain and building arrays must have the same shape")
    if mode == "agl":
        return t + np.maximum(b, 0.0)
    if mode == "absolute":
        return np.maximum(t, b)
    raise ValueError("mode must be 'agl' or 'absolute'")


def point_in_polygon(lons, lats, ring) -> np.ndarray:
    """Even-odd ray cast.  *ring* is an (n, 2) array of (lon, lat) vertices."""
    r = np.asarray(ring, dtype=float)
    if r.ndim != 2 or r.shape[1] != 2 or r.shape[0] < 3:
        raise ValueError("ring must be an (n >= 3, 2) array of lon/lat")
    x, y = np.broadcast_arrays(np.asarray(lons, dtype=float),
                              np.asarray(lats, dtype=float))
    inside = np.zeros(x.shape, dtype=bool)
    j = r.shape[0] - 1
    with np.errstate(divide="ignore", invalid="ignore"):
        for i in range(r.shape[0]):
            xi, yi = r[i]
            xj, yj = r[j]
            crosses = ((yi > y) != (yj > y))
            x_int = (xj - xi) * (y - yi) / (yj - yi) + xi
            inside ^= crosses & (x < x_int)
            j = i
    return inside


def rasterize_polygons(polygons, west: float, south: float, east: float,
                       north: float, nx: int, ny: int) -> HeightRaster:
    """Rasterise ``(ring, height_m)`` pairs, keeping the maximum height.

    *ring* is an (n, 2) array of (lon, lat).  Heights at or below zero are
    ignored.  Overlapping footprints keep the tallest building.
    """
    if nx < 1 or ny < 1:
        raise ValueError("nx and ny must be positive")
    lons = np.linspace(west, east, nx)
    lats = np.linspace(north, south, ny)  # row 0 = north
    lon_g, lat_g = np.meshgrid(lons, lats)
    heights = np.zeros((ny, nx))
    for ring, h in polygons:
        h = float(h)
        if h <= 0.0:
            continue
        inside = point_in_polygon(lon_g, lat_g, ring)
        heights[inside] = np.maximum(heights[inside], h)
    return HeightRaster(west, south, east, north, heights)


def load_height_geotiff(path: str | Path) -> HeightRaster:
    """Single-band GeoTIFF of heights (north-up rasters only)."""
    import rasterio

    with rasterio.open(path) as ds:
        arr = ds.read(1).astype(float)
        b = ds.bounds
    return HeightRaster(b.left, b.bottom, b.right, b.top, arr)


def save_height_npz(path: str | Path, raster: HeightRaster) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, west=raster.west, south=raster.south,
                        east=raster.east, north=raster.north,
                        heights_m=raster.heights_m)
    return path


def load_height_npz(path: str | Path) -> HeightRaster:
    with np.load(Path(path)) as d:
        return HeightRaster(float(d["west"]), float(d["south"]),
                            float(d["east"]), float(d["north"]),
                            np.asarray(d["heights_m"], dtype=float))
