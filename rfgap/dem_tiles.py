"""Terrarium raster-DEM tiles from the cached Copernicus DEM.

MapLibre's 3-D view needs a ``raster-dem`` source.  Online it uses the AWS
terrarium tiles; offline this module samples the same Copernicus DEM the
engine uses and encodes terrarium PNGs, so a tilted map has relief with no
network.  The PNG encoder is minimal (8-bit RGB, no image library).

Vendored from adsim (``adsim/dem_tiles.py``), which is our own codebase.
"""
from __future__ import annotations

import math
import struct
import zlib

import numpy as np

TILE_SIZE = 256
MIN_ZOOM = 0          # accepted range; low zooms below DETAIL_MIN_ZOOM are flat
DETAIL_MIN_ZOOM = 6   # the 30 m DEM adds nothing below this
MAX_ZOOM = 10


def tile_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """(west, south, east, north) in degrees of a Web Mercator tile."""
    if z < 0:
        raise ValueError("zoom cannot be negative")
    n = 2 ** z
    if not (0 <= x < n and 0 <= y < n):
        raise ValueError("tile index outside the zoom level")
    west = x / n * 360.0 - 180.0
    east = (x + 1) / n * 360.0 - 180.0

    def lat(row: float) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * row / n))))

    return west, lat(y + 1), east, lat(y)


def tile_latlon(z: int, x: int, y: int,
                size: int = TILE_SIZE) -> tuple[np.ndarray, np.ndarray]:
    """Latitude and longitude of every pixel centre of a tile."""
    tile_bounds(z, x, y)                      # validates the indices
    n = 2 ** z
    xs = (x + (np.arange(size) + 0.5) / size) / n
    ys = (y + (np.arange(size) + 0.5) / size) / n
    lons = xs * 360.0 - 180.0
    lats = np.degrees(np.arctan(np.sinh(math.pi * (1.0 - 2.0 * ys))))
    return np.meshgrid(lats, lons, indexing="ij")


def terrarium_rgb(elev_m) -> np.ndarray:
    """Encode elevation (m) as terrarium RGB: h = R*256 + G + B/256 - 32768."""
    v = np.asarray(elev_m, dtype=float) + 32768.0
    v = np.clip(np.round(v * 256.0), 0, 256 ** 3 - 1).astype(np.uint32)
    return np.stack([(v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF],
                    axis=-1).astype(np.uint8)


def decode_terrarium(rgb) -> np.ndarray:
    """Inverse of :func:`terrarium_rgb` (used by the tests)."""
    a = np.asarray(rgb, dtype=float)
    return a[..., 0] * 256.0 + a[..., 1] + a[..., 2] / 256.0 - 32768.0


def encode_png(rgb: np.ndarray) -> bytes:
    """Minimal 8-bit RGB PNG encoder, so no image library is required."""
    a = np.asarray(rgb, dtype=np.uint8)
    if a.ndim != 3 or a.shape[2] != 3:
        raise ValueError("expected (height, width, 3) RGB")
    h, w = a.shape[:2]
    raw = b"".join(b"\x00" + a[i].tobytes() for i in range(h))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + kind + payload +
                struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
