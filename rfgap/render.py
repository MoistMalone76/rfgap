"""Text rendering for profiles (console tools, reports).

The profile grid is a coarse ASCII sketch, not a precision plot: each
column is a downsample of the sampled path (surface = maximum, line of
sight = mean), each row an elevation band.  ``#`` is the surface, ``.`` the
line of sight, ``|`` a diffracting edge between surface and line of sight,
``A`` the antenna and ``T`` the target.
"""
from __future__ import annotations

import numpy as np


def _downsample(values: np.ndarray, width: int, mode: str) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    n = v.size
    if width >= n:
        idx = np.linspace(0, n - 1, width).round().astype(int)
        return v[idx]
    edges = np.linspace(0, n, width + 1).round().astype(int)
    out = np.empty(width)
    for i in range(width):
        chunk = v[edges[i]:max(edges[i + 1], edges[i] + 1)]
        out[i] = chunk.max() if mode == "max" else chunk.mean()
    return out


def ascii_profile(distances_km, surface_m, los_m, *, width: int = 100,
                  height: int = 16, edges=(), tx_alt_m: float | None = None,
                  rx_alt_m: float | None = None) -> str:
    """ASCII elevation profile along one path.

    *edges* is an iterable of sample indices that diffract; they are drawn
    as vertical bars from the surface up to the line of sight.  *tx_alt_m*
    and *rx_alt_m* default to the line-of-sight ends.
    """
    d = np.asarray(distances_km, dtype=float)
    z = np.asarray(surface_m, dtype=float)
    los = np.asarray(los_m, dtype=float)
    if not (d.shape == z.shape == los.shape):
        raise ValueError("arrays must have the same shape")
    if d.ndim != 1 or d.size < 2:
        raise ValueError("need at least two points")
    if width < 8 or height < 3:
        raise ValueError("width must be >= 8 and height >= 3")

    zc = _downsample(z, width, "max")
    lc = _downsample(los, width, "mean")
    heights = [zc.min(), lc.min(), zc.max(), lc.max()]
    if tx_alt_m is not None:
        heights.append(tx_alt_m)
    if rx_alt_m is not None:
        heights.append(rx_alt_m)
    lo = float(min(heights))
    hi = float(max(heights))
    if hi - lo < 1e-6:
        hi = lo + 1.0

    def row_of(value: float) -> int:
        r = int(round((value - lo) / (hi - lo) * (height - 1)))
        return min(max(r, 0), height - 1)

    grid = [[" "] * width for _ in range(height)]
    for c in range(width):
        top = row_of(zc[c])
        for r in range(top + 1):
            grid[r][c] = "#"
        grid[row_of(lc[c])][c] = "."

    n = d.size
    for e in edges:
        c = int(round(e / (n - 1) * (width - 1)))
        r_top = row_of(lc[c])
        r_bottom = row_of(zc[c])
        if r_bottom < r_top:
            r_bottom, r_top = r_top, r_bottom
        for r in range(r_top + 1, r_bottom):
            grid[r][c] = "|"

    grid[row_of(tx_alt_m if tx_alt_m is not None else lc[0])][0] = "A"
    grid[row_of(rx_alt_m if rx_alt_m is not None else lc[-1])][width - 1] = "T"

    lines = ["".join(row).rstrip() for row in reversed(grid)]
    scale = f"  {hi:.0f} m"
    lines.insert(0, scale)
    lines.append("  " + " " * (width - len(f"{lo:.0f} m")) + f"{lo:.0f} m")
    return "\n".join(lines)
