"""Antenna patterns for rfgap: gain (dBi) versus azimuth and elevation.

Four shapes are built in:

* ``isotropic`` - constant gain, the planning default;
* ``monopole``  - a vertical whip/monopole over ground: omnidirectional in
  azimuth, ``20 log10(cos(el))`` towards the zenith, floored;
* ``panel``     - a directional lobe: maximum gain at boresight, Gaussian
  roll-off with the half-power beamwidths, flat front-to-back ratio behind;
* ``custom``    - a measured or simulated dBi grid, bilinearly interpolated,
  with azimuth wrapping at 360 degrees.

Gains are one-way and do not include cable loss (that is ``system_loss_db``
in the link budget).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DEFAULT_ELEVATION_FLOOR_DB = -20.0
_KINDS = ("isotropic", "monopole", "panel", "dipole", "custom")
_POLARIZATIONS = ("vertical", "horizontal", "rhcp", "lhcp")
C_M_S = 299_792_458.0


def polarization_mismatch_db(tx: str, rx: str,
                             cross_pol_loss_db: float = 20.0) -> float:
    """Polarization mismatch loss (dB) between two antennas.

    Orthogonal linear (V/H) or opposite circular (RHCP/LHCP) pairs lose
    ``cross_pol_loss_db``; a circular-to-linear pair loses 3 dB (half the
    power is in the wanted sense); everything else matches.
    """
    for p in (tx, rx):
        if p not in _POLARIZATIONS:
            raise ValueError(f"unknown polarization {p!r}")
    if cross_pol_loss_db < 0:
        raise ValueError("cross polarization loss cannot be negative")
    circular = ("rhcp", "lhcp")
    if tx == rx:
        return 0.0
    if tx in circular and rx in circular:
        return cross_pol_loss_db
    if (tx in circular) != (rx in circular):
        return 3.0
    return cross_pol_loss_db


def _out(x):
    return float(x) if np.ndim(x) == 0 else x


@dataclass
class AntennaPattern:
    """Gain pattern of one antenna; see the module docstring for ``kind``."""

    kind: str = "isotropic"
    gain_dbi: float = 0.0
    azimuth_deg: float = 0.0           # boresight azimuth (panel) / dipole axis
    h_beamwidth_deg: float = 60.0      # half-power (panel)
    v_beamwidth_deg: float = 20.0      # half-power (panel)
    front_to_back_db: float = 20.0     # panel
    floor_db: float = DEFAULT_ELEVATION_FLOOR_DB
    orientation: str = "vertical"      # dipole: vertical or horizontal
    polarization: str = "vertical"     # vertical, horizontal, rhcp, lhcp
    frequency_mhz: float | None = None  # dipole: enables the ground lobe
    ground_height_m: float = 0.0       # dipole: height above ground
    grid: np.ndarray | None = None     # custom: (n_az, n_el) dBi
    grid_azimuths_deg: np.ndarray | None = None
    grid_elevations_deg: np.ndarray | None = None
    name: str = ""

    def __post_init__(self) -> None:
        if self.kind not in _KINDS:
            raise ValueError(f"kind must be one of {_KINDS}")
        if self.kind == "panel":
            if self.h_beamwidth_deg <= 0 or self.v_beamwidth_deg <= 0:
                raise ValueError("beamwidths must be positive")
            if self.front_to_back_db < 0:
                raise ValueError("front_to_back_db cannot be negative")
        if self.kind == "dipole" and self.orientation not in ("vertical", "horizontal"):
            raise ValueError("dipole orientation must be vertical or horizontal")
        if self.frequency_mhz is not None and self.frequency_mhz <= 0:
            raise ValueError("frequency_mhz must be positive")
        if self.polarization not in _POLARIZATIONS:
            raise ValueError(f"polarization must be one of {_POLARIZATIONS}")
        if self.ground_height_m < 0:
            raise ValueError("ground_height_m cannot be negative")
        if self.kind == "custom":
            g = np.asarray(self.grid, dtype=float)
            if g.ndim != 2 or min(g.shape) < 2:
                raise ValueError("custom grid must be 2-D with 2+ rows and columns")
            azs = np.asarray(self.grid_azimuths_deg, dtype=float)
            els = np.asarray(self.grid_elevations_deg, dtype=float)
            if azs.shape != (g.shape[0],) or els.shape != (g.shape[1],):
                raise ValueError("grid axes must match the grid shape")
            if np.any(np.diff(azs) <= 0) or np.any(np.diff(els) <= 0):
                raise ValueError("grid axes must be strictly ascending")
            if azs[0] < 0 or azs[-1] >= 360:
                raise ValueError("grid azimuths must be in [0, 360)")
            self.grid = g
            self.grid_azimuths_deg = azs
            self.grid_elevations_deg = els

    def peak_gain_dbi(self) -> float:
        """Maximum gain of the pattern in dBi."""
        if self.kind in ("isotropic", "monopole", "panel"):
            return float(self.gain_dbi)
        if self.kind == "custom":
            return float(np.max(self.grid))
        # dipole: symmetric in azimuth, so scan elevation at broadside
        el = np.arange(0.0, 90.25, 0.5)
        return float(np.max(self.gain(self.azimuth_deg, el)))

    def gain(self, azimuth_deg, elevation_deg):
        """Gain in dBi at a direction; scalars in, scalar out."""
        az = np.asarray(azimuth_deg, dtype=float)
        el = np.clip(np.asarray(elevation_deg, dtype=float), -90.0, 90.0)
        az, el = np.broadcast_arrays(az, el)
        if self.kind == "isotropic":
            g = np.full(az.shape, self.gain_dbi)
        elif self.kind == "monopole":
            with np.errstate(divide="ignore"):
                roll = 20.0 * np.log10(
                    np.maximum(np.cos(np.radians(el)), 1e-12))
            g = self.gain_dbi + np.maximum(roll, self.floor_db)
        elif self.kind == "panel":
            delta_az = (az - self.azimuth_deg + 180.0) % 360.0 - 180.0
            g = (self.gain_dbi
                 - 12.0 * (delta_az / self.h_beamwidth_deg) ** 2
                 - 12.0 * (el / self.v_beamwidth_deg) ** 2)
            back = np.abs(delta_az) > 90.0
            g = np.where(back, self.gain_dbi - self.front_to_back_db, g)
            g = np.maximum(g, self.gain_dbi -
                           max(self.front_to_back_db, 20.0))
        elif self.kind == "dipole":
            # half-wave dipole: F(theta) = |cos(pi/2 cos theta) / sin theta|,
            # theta measured from the dipole axis
            delta_az = (az - self.azimuth_deg + 180.0) % 360.0 - 180.0
            if self.orientation == "vertical":
                cos_theta = np.sin(np.radians(el))
            else:
                cos_theta = (np.cos(np.radians(el))
                             * np.cos(np.radians(delta_az)))
            theta = np.arccos(np.clip(cos_theta, -1.0, 1.0))
            with np.errstate(divide="ignore", invalid="ignore"):
                f = np.abs(np.cos(np.pi / 2 * np.cos(theta))
                           / np.sin(theta))
            f = np.where(np.isfinite(f), f, 0.0)
            g = 2.15 + 20.0 * np.log10(np.maximum(f, 1e-9))
            if self.frequency_mhz is not None:
                # two-ray ground lobe: horizontal polarization is out of
                # phase with its image (sin), vertical is in phase (cos).
                # A low horizontal dipole peaks overhead: NVIS.
                lam = C_M_S / (self.frequency_mhz * 1e6)
                k = 2.0 * np.pi / lam
                arg = k * self.ground_height_m * np.sin(np.radians(el))
                factor = (np.abs(np.sin(arg)) if self.orientation == "horizontal"
                          else np.abs(np.cos(arg)))
                with np.errstate(divide="ignore"):
                    lobe = 20.0 * np.log10(np.maximum(2.0 * factor, 1e-9))
                g = g + lobe
            g = np.maximum(g, self.floor_db)
        else:
            g = self._custom_gain(az, el)
        return _out(g)

    def _custom_gain(self, az: np.ndarray, el: np.ndarray) -> np.ndarray:
        azs = self.grid_azimuths_deg
        els = self.grid_elevations_deg
        g = self.grid
        azq = np.mod(az, 360.0).ravel()
        elq = np.clip(el, els[0], els[-1]).ravel()
        # elevation: linear between the bracketing rows of the table
        j = np.clip(np.searchsorted(els, elq, side="right") - 1,
                    0, els.size - 2)
        t = (elq - els[j]) / (els[j + 1] - els[j])
        # azimuth: the two bracketing columns; the last wraps to the first
        i0 = np.clip(np.searchsorted(azs, azq, side="right") - 1,
                     0, azs.size - 1)
        i1 = (i0 + 1) % azs.size
        az0 = azs[i0]
        az1 = np.where(i1 == 0, azs[0] + 360.0, azs[i1])
        f = np.clip((azq - az0) / (az1 - az0), 0.0, 1.0)
        v0 = g[i0, j] * (1.0 - t) + g[i0, j + 1] * t
        v1 = g[i1, j] * (1.0 - t) + g[i1, j + 1] * t
        return (v0 * (1.0 - f) + v1 * f).reshape(az.shape)
