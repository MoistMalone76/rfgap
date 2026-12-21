"""Ground elevation from the local Copernicus DEM tile cache.

The cache is shared with adsim
(``C:\\Projects\\Radar\\adsim\\data\\terrain\\dem``) by default; set
``RFGAP_DEM_DIR`` to point elsewhere.  The tile lookup is a small vendored
copy of adsim's ``GroundModel`` (``adsim/ground.py``), kept read-only.
"""
from __future__ import annotations

import math
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

_TILE_RE = re.compile(r"_([NS])(\d{2})_00_([EW])(\d{3})_00_DEM\.tif$")


def default_dem_dir() -> Path:
    """RFGAP_DEM_DIR, else the sibling adsim cache, else ./data/dem."""
    env = os.environ.get("RFGAP_DEM_DIR")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    sibling = here.parents[2] / "adsim" / "data" / "terrain" / "dem"
    if sibling.is_dir():
        return sibling
    return here.parents[1] / "data" / "dem"


class Ground:
    """Ground height lookup over a folder of Copernicus DEM 1-degree tiles."""

    def __init__(self, dem_dir: str | Path | None = None,
                 max_open: int = 4):
        self.dir = Path(dem_dir) if dem_dir is not None else default_dem_dir()
        self.tiles: dict[tuple[int, int], Path] = {}
        self._open: OrderedDict[tuple[int, int], tuple] = OrderedDict()
        self.max_open = max(0, int(max_open))
        # The API serves requests from a thread pool: dataset handles and
        # the LRU order must not be mutated concurrently (RLock because
        # _tile is called from within locked sections).
        self._lock = threading.RLock()
        if self.dir.is_dir():
            self._index()

    def _index(self) -> None:
        for path in self.dir.glob("*.tif"):
            m = _TILE_RE.search(path.name)
            if not m:
                continue
            lat = int(m.group(2)) * (1 if m.group(1) == "N" else -1)
            lon = int(m.group(4)) * (1 if m.group(3) == "E" else -1)
            self.tiles[(lat, lon)] = path

    @property
    def available(self) -> bool:
        return bool(self.tiles)

    def has_cover(self, lat: float, lon: float) -> bool:
        return (math.floor(lat), math.floor(lon)) in self.tiles

    def _tile(self, key: tuple[int, int]):
        with self._lock:
            cached = self._open.get(key)
            if cached is not None:
                self._open.move_to_end(key)
                return cached
            import rasterio

            ds = rasterio.open(self.tiles[key])
            entry = (ds, ds.read(1))
            self._open[key] = entry
            if self.max_open and len(self._open) > self.max_open:
                _, (old, _) = self._open.popitem(last=False)
                old.close()
            return entry

    def close(self) -> None:
        """Close the cached datasets; safe to call twice (the API does at exit)."""
        with self._lock:
            for ds, _ in self._open.values():
                ds.close()
            self._open.clear()

    def elevation(self, lat: float, lon: float) -> float | None:
        """Ground height in metres, or None where no DEM tile is on disk."""
        key = (math.floor(lat), math.floor(lon))
        if key not in self.tiles:
            return None
        with self._lock:
            ds, arr = self._tile(key)
            row, col = ds.index(lon, lat)
            if not (0 <= row < arr.shape[0] and 0 <= col < arr.shape[1]):
                return None
            return float(arr[row, col])

    def elevations(self, lats, lons) -> np.ndarray:
        """Vectorised lookup; NaN where no DEM tile covers a point."""
        import rasterio.transform as rt

        la, lo = np.broadcast_arrays(np.asarray(lats, dtype=float),
                                    np.asarray(lons, dtype=float))
        out = np.full(la.shape, np.nan)
        kla = np.floor(la).astype(int)
        klo = np.floor(lo).astype(int)
        for a, b in set(zip(kla.ravel().tolist(), klo.ravel().tolist())):
            if (a, b) not in self.tiles:
                continue
            mask = (kla == a) & (klo == b)
            with self._lock:
                ds, arr = self._tile((a, b))
                rows, cols = rt.rowcol(ds.transform, lo[mask], la[mask])
            rows = np.asarray(rows)
            cols = np.asarray(cols)
            valid = ((rows >= 0) & (rows < arr.shape[0]) &
                     (cols >= 0) & (cols < arr.shape[1]))
            vals = np.full(rows.shape, np.nan)
            vals[valid] = arr[rows[valid], cols[valid]]
            out[mask] = vals
        return out
