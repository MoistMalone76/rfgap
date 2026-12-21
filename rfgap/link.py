"""Link budget for rfgap: radio power, antennas and target height.

One-way budget in the same form as adsim's ``RadioLink``
(``adsim/radio.py``), extended with the diffraction excess loss from
:mod:`rfgap.diffraction`.  A *target* is the other end of the link: a
ground station (a few metres above ground) or an aircraft (altitude above
ground level).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .antenna import AntennaPattern, polarization_mismatch_db
from .clutter import p2108_terrestrial_loss_db, p2109_entry_loss_db
from .diffraction import K_STANDARD, EdgeHit, Profile, diffraction_loss_db
from .hf import (MAX_FREQ_MHZ, MIN_FREQ_MHZ, GroundConstants, SkywaveModel,
                 SkywaveState, groundwave_excess_loss_db, skywave_loss_db)
from .vegetation import Vegetation

FSPL_CONST_DB = 32.44          # FSPL = 20 log d_km + 20 log f_MHz + 32.44
THERMAL_NOISE_DBM_HZ = -174.0  # kTB at 290 K


@dataclass
class RadioLink:
    """One-way radio link: power, antennas, receiver and losses."""

    id: str
    name: str
    frequency_mhz: float = 300.0
    tx_power_w: float = 25.0
    tx_gain_dbi: float = 3.0
    rx_gain_dbi: float = 2.0
    system_loss_db: float = 3.0
    bandwidth_khz: float = 25.0
    noise_figure_db: float = 5.0
    required_snr_db: float = 10.0
    tx_height_m: float = 15.0
    solid_margin_db: float = 10.0
    cross_pol_loss_db: float = 20.0
    tx_antenna: AntennaPattern | None = None
    rx_antenna: AntennaPattern | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        for name in ("frequency_mhz", "tx_power_w", "bandwidth_khz"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.tx_height_m < 0:
            raise ValueError("tx_height_m cannot be negative")
        if self.noise_figure_db < 0:
            raise ValueError("noise_figure_db cannot be negative")

    @property
    def tx_power_dbm(self) -> float:
        return 10.0 * math.log10(self.tx_power_w * 1000.0)

    def _budget_gains(self, azimuth_deg: float | None = None,
                      elevation_deg: float | None = None) -> tuple[float, float]:
        """(tx, rx) gains for the budget: pattern or scalar, with mismatch."""
        directional = azimuth_deg is not None and elevation_deg is not None
        if self.tx_antenna is None:
            tx = self.tx_gain_dbi
        elif directional:
            tx = self.tx_antenna.gain(azimuth_deg, elevation_deg)
        else:
            tx = self.tx_antenna.peak_gain_dbi()
        if self.rx_antenna is None:
            rx = self.rx_gain_dbi
        elif directional:
            rx = self.rx_antenna.gain(azimuth_deg + 180.0, -elevation_deg)
        else:
            rx = self.rx_antenna.peak_gain_dbi()
        if self.tx_antenna is not None and self.rx_antenna is not None:
            rx -= polarization_mismatch_db(self.tx_antenna.polarization,
                                           self.rx_antenna.polarization,
                                           self.cross_pol_loss_db)
        return float(tx), float(rx)

    @property
    def eirp_dbm(self) -> float:
        tx, _ = self._budget_gains()
        return self.tx_power_dbm + tx

    @property
    def noise_floor_dbm(self) -> float:
        return THERMAL_NOISE_DBM_HZ + 10.0 * math.log10(self.bandwidth_khz * 1000.0)

    @property
    def sensitivity_dbm(self) -> float:
        return (self.noise_floor_dbm + self.noise_figure_db +
                self.required_snr_db)

    def fspl_db(self, distance_km: float) -> float:
        if distance_km <= 0:
            raise ValueError("distance must be positive")
        return (20.0 * math.log10(distance_km) +
                20.0 * math.log10(self.frequency_mhz) + FSPL_CONST_DB)

    def margin_db(self, distance_km: float, excess_loss_db: float = 0.0,
                  azimuth_deg: float | None = None,
                  elevation_deg: float | None = None) -> float:
        """Receiver margin over sensitivity, after diffraction and other loss."""
        tx, rx = self._budget_gains(azimuth_deg, elevation_deg)
        rx_dbm = (self.tx_power_dbm + tx + rx -
                  self.system_loss_db - self.fspl_db(distance_km) -
                  excess_loss_db)
        return rx_dbm - self.sensitivity_dbm

    def antenna_gains(self, azimuth_deg: float,
                      elevation_deg: float) -> tuple[float, float]:
        """(tx, rx) gains in dBi for a direction; patterns if set, else scalars."""
        return self._budget_gains(azimuth_deg, elevation_deg)

    def max_range_km(self) -> float:
        """Free-space range at which the margin is zero."""
        tx, rx = self._budget_gains()
        budget = (self.tx_power_dbm + tx + rx -
                  self.system_loss_db - self.sensitivity_dbm - FSPL_CONST_DB -
                  20.0 * math.log10(self.frequency_mhz))
        return 10.0 ** (budget / 20.0)

    def status(self, margin_db: float) -> str:
        if margin_db >= self.solid_margin_db:
            return "solid"
        if margin_db >= 0.0:
            return "marginal"
        return "no_link"


@dataclass
class Target:
    """The far end of the link: a ground station or an air target.

    ``height_m`` is above ground level: antenna height for a ground target,
    altitude AGL for an air target.
    """

    kind: str = "ground"  # "ground" | "air"
    height_m: float = 2.0

    def __post_init__(self) -> None:
        if self.kind not in ("ground", "air"):
            raise ValueError("kind must be 'ground' or 'air'")
        if self.height_m < 0:
            raise ValueError("height_m cannot be negative")

    @property
    def is_air(self) -> bool:
        return self.kind == "air"


@dataclass
class LinkResult:
    """Combined path loss and margin for one profile and one link."""

    distance_km: float
    fspl_db: float
    diffraction_loss_db: float
    total_loss_db: float
    rx_power_dbm: float
    margin_db: float
    status: str
    method: str
    edges: list[EdgeHit] = field(default_factory=list)
    clutter_loss_db: float = 0.0
    bel_loss_db: float = 0.0
    groundwave_loss_db: float = 0.0
    skywave_loss_db: float | None = None
    vegetation_loss_db: float = 0.0
    calibration_db: float = 0.0
    tx_gain_dbi: float = 0.0
    rx_gain_dbi: float = 0.0
    diffraction_in_total: bool = True


def profile_for_target(elevations_m, step_m: float, tx_ground_alt_m: float,
                       link: RadioLink, target: Target,
                       k: float | None = K_STANDARD) -> Profile:
    """Profile between the antenna base and a ground or air target.

    The transmitter sits ``link.tx_height_m`` above the base ground; the
    receiver sits ``target.height_m`` above the terrain at the far end.
    """
    z = np.asarray(elevations_m, dtype=float)
    if z.ndim != 1 or z.size < 2:
        raise ValueError("elevations_m must be a 1-D array of 2+ samples")
    rx_alt = float(z[-1]) + target.height_m
    return Profile(z, step_m, tx_ground_alt_m + link.tx_height_m, rx_alt,
                   link.frequency_mhz, k)


def analyse_link(profile: Profile, link: RadioLink, method: str = "deygout",
                 max_edges: int = 3, clutter_p: float | None = None,
                 bel_p: float | None = None,
                 building: str = "traditional",
                 groundwave: GroundConstants | None = None,
                 skywave: SkywaveModel | None = None,
                 skywave_state: SkywaveState | None = None,
                 vegetation: Vegetation | None = None,
                 calibration_db: float = 0.0,
                 azimuth_deg: float | None = None,
                 elevation_deg: float | None = None) -> LinkResult:
    """Free-space + diffraction (+ clutter, entry, ground wave, skywave) loss.

    Antenna patterns need the direction of the path: pass *azimuth_deg* and
    *elevation_deg* (from the transmitter) whenever the link has a pattern.
    *clutter_p* adds the ITU-R P.2108 terrestrial clutter loss at that
    percentage of locations.  *bel_p* adds ITU-R P.2109 building entry loss
    for an indoor receiver at that probability (0-1), for the given
    *building* class.  *groundwave* adds the HF ground-wave loss over free
    space (ITU-R P.368 method, see :mod:`rfgap.hf`); it is skipped outside
    the model's 0.01-30 MHz band and only valid for frequencies up to
    30 MHz.  *skywave* adds an ionospheric model's excess loss when the
    model can assess the path (None means it cannot: skip zone, above the
    MUF, or no engine).  Ground wave and skywave are alternative paths, not
    added losses: when both are given, the path with the lower excess loss
    is used.  When the skywave path wins, the terrain diffraction loss is
    still reported (``diffraction_loss_db``) but excluded from the total
    (``diffraction_in_total`` is False), because the ray leaves the terrain
    behind.  All default to off.
    """
    needs_angles = (link.tx_antenna is not None or link.rx_antenna is not None)
    if needs_angles and (azimuth_deg is None or elevation_deg is None):
        raise ValueError("azimuth_deg and elevation_deg are required when "
                         "antenna patterns are set")
    az = 0.0 if azimuth_deg is None else float(azimuth_deg)
    el = 0.0 if elevation_deg is None else float(elevation_deg)
    tx_gain, rx_gain = link.antenna_gains(az, el)

    diff = diffraction_loss_db(profile, method, max_edges)
    d_km = profile.distance_m / 1000.0
    fspl = link.fspl_db(d_km)
    clutter = (p2108_terrestrial_loss_db(profile.freq_mhz / 1000.0, d_km,
                                        clutter_p)
               if clutter_p is not None else 0.0)
    bel = (p2109_entry_loss_db(profile.freq_mhz / 1000.0, bel_p, el,
                               building)
           if bel_p is not None else 0.0)
    groundwave_loss = 0.0
    has_groundwave = (groundwave is not None
                      and MIN_FREQ_MHZ <= profile.freq_mhz <= MAX_FREQ_MHZ)
    if has_groundwave:
        h_tx = max(0.0, profile.tx_alt_m - float(profile.elevations_m[0]))
        h_rx = max(0.0, profile.rx_alt_m - float(profile.elevations_m[-1]))
        groundwave_loss = groundwave_excess_loss_db(
            profile.freq_mhz, d_km, groundwave, h_tx_m=h_tx, h_rx_m=h_rx)
    sky = (skywave_loss_db(skywave, frequency_mhz=profile.freq_mhz,
                           distance_km=d_km, elevation_deg=el,
                           state=skywave_state)
           if skywave is not None else None)
    veg = (vegetation.loss_db(profile.freq_mhz)
           if vegetation is not None else 0.0)
    if has_groundwave and sky is not None:
        hf_path_loss = min(groundwave_loss, sky)
        skywave_used = sky <= groundwave_loss
    elif has_groundwave:
        hf_path_loss = groundwave_loss
        skywave_used = False
    elif sky is not None:
        hf_path_loss = sky
        skywave_used = True
    else:
        hf_path_loss = 0.0
        skywave_used = False
    # A skywave path leaves the terrain behind: its P.526 diffraction loss
    # is not part of that path.  It stays reported, but is not summed.
    diffraction_in_total = not skywave_used
    terrain_loss = diff.excess_loss_db if diffraction_in_total else 0.0
    total = (fspl + terrain_loss + clutter + bel + hf_path_loss
             + veg + calibration_db)
    rx_dbm = (link.tx_power_dbm + tx_gain + rx_gain -
              link.system_loss_db - total)
    margin = rx_dbm - link.sensitivity_dbm
    return LinkResult(
        distance_km=d_km,
        fspl_db=fspl,
        diffraction_loss_db=diff.excess_loss_db,
        total_loss_db=total,
        rx_power_dbm=rx_dbm,
        margin_db=margin,
        status=link.status(margin),
        method=method,
        edges=diff.edges,
        clutter_loss_db=clutter,
        bel_loss_db=bel,
        groundwave_loss_db=groundwave_loss,
        skywave_loss_db=sky,
        vegetation_loss_db=veg,
        calibration_db=calibration_db,
        tx_gain_dbi=tx_gain,
        rx_gain_dbi=rx_gain,
        diffraction_in_total=diffraction_in_total,
    )
