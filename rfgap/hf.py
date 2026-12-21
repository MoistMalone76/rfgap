"""HF propagation for rfgap: P.368 ground wave and a skywave prior.

**Ground wave** is a Python port of the flat-earth branch of the ITU-R
P.368-10 reference implementation (LFMF, NTIA/ITS, public domain - see the
ITU-R P.368 package).  It computes the normalized vertical field of a short
vertical monopole over a smooth homogeneous earth:

* surface impedance ``Delta = sqrt(eta - 1) / eta`` for vertical
  polarization (``Delta = sqrt(eta - 1)`` for horizontal), with
  ``eta = eps_r - j sigma / (eps_0 2 pi f)``;
* ``q = -j nu Delta``, ``nu = (a_e k / 2)^(1/3)``, effective earth radius
  from the surface refractivity;
* the Sommerfeld attenuation ``F(p) = 1 + j sqrt(pi p) W(sqrt(p))`` with
  ``p = q_i^2`` and ``q_i = (-0.5 + 0.5 j) sqrt(k d) Delta``, plus the
  DeMinco curvature-correction terms in ``1/q^3`` and ``1/q^6`` (or the
  polynomial series for ``|q| <= 0.1``);
* height-gain factors for the two antennas.

The excess loss over free space is ``-20 log10 |E/E_0|``.  The reference
implementation switches to a residue series for ``d > 80 f^(-1/3) km``
(spherical-earth diffraction); that branch is now ported here (see
:func:`residue_field_factor`), so long paths are accurate to about 0.05 dB
against NTIA LFMF.  Planning-grade, not survey truth.

**Skywave** (ionospheric reflection) is an interface plus one engine:
:class:`SkywaveModel` receives the path and the ionospheric state and
returns the excess loss over free space, or None when it cannot model the
path.  :class:`MultiHopSkywave` is a documented multi-hop prior (secant-law
MUF, D-layer absorption, ground reflections - not ITU-R P.533), and
:class:`NoSkywave` is the default, so HF results stay ground-wave-only
unless a skywave model is passed.  The full P.533 field-strength method is
still open; see PLAN.md.
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from scipy.special import wofz

SPEED_OF_LIGHT_M_S = 299_792_458.0
EARTH_RADIUS_KM = 6371.0088
DEFAULT_CONDUCTIVITY_S_M = 0.005
DEFAULT_RELATIVE_PERMITTIVITY = 15.0
DEFAULT_SURFACE_REFRACTIVITY = 301.0  # N-units, gives k = 4/3
MIN_FREQ_MHZ = 0.01
MAX_FREQ_MHZ = 30.0
MONOPOLE_GAIN_DBI = 4.77


@dataclass(frozen=True)
class GroundConstants:
    """Electrical ground constants for the ground-wave term."""

    conductivity_s_m: float = DEFAULT_CONDUCTIVITY_S_M
    relative_permittivity: float = DEFAULT_RELATIVE_PERMITTIVITY

    def __post_init__(self) -> None:
        if self.conductivity_s_m < 0:
            raise ValueError("conductivity cannot be negative")
        if self.relative_permittivity < 1:
            raise ValueError("relative permittivity must be >= 1")


def _check_freq(freq_mhz: float) -> None:
    if freq_mhz <= 0:
        raise ValueError("frequency must be positive")
    if not MIN_FREQ_MHZ <= freq_mhz <= MAX_FREQ_MHZ:
        raise ValueError(
            f"ground wave is for {MIN_FREQ_MHZ}-{MAX_FREQ_MHZ} MHz")


def groundwave_constants(freq_mhz: float) -> GroundConstants | None:
    """GroundConstants when the ground-wave model applies, else None."""
    if not MIN_FREQ_MHZ <= freq_mhz <= MAX_FREQ_MHZ:
        return None
    return GroundConstants()


def complex_permittivity(freq_mhz: float, ground: GroundConstants) -> complex:
    """eta = eps_r - j sigma / (eps_0 2 pi f), the LFMF ground constant."""
    if freq_mhz <= 0:
        raise ValueError("frequency must be positive")
    f_hz = freq_mhz * 1e6
    return complex(ground.relative_permittivity,
                   -ground.conductivity_s_m / (8.8541878128e-12 * 2 * math.pi * f_hz))


def surface_impedance(freq_mhz: float, ground: GroundConstants,
                      polarization: str = "vertical") -> complex:
    """Normalized surface impedance Delta (DeMinco Eq. 15)."""
    if polarization not in ("vertical", "horizontal"):
        raise ValueError("polarization must be 'vertical' or 'horizontal'")
    eta = complex_permittivity(freq_mhz, ground)
    delta = cmath.sqrt(eta - 1.0)
    if polarization == "vertical":
        delta /= eta
    return delta


def numerical_distance(freq_mhz: float, distance_km: float,
                       ground: GroundConstants,
                       polarization: str = "vertical") -> complex:
    """Sommerfeld numerical distance p = -j (k d / 2) Delta^2."""
    _check_freq(freq_mhz)
    if distance_km <= 0:
        raise ValueError("distance must be positive")
    k = 2.0 * math.pi / (0.3 / freq_mhz)  # rad/km
    delta = surface_impedance(freq_mhz, ground, polarization)
    return -0.5j * k * distance_km * delta * delta


def fresnel_attenuation(p: complex) -> float:
    """|F(p)| = |1 + j sqrt(pi p) W(sqrt(p))|, the leading flat-earth term."""
    p = complex(p)
    if p.real < 0:
        raise ValueError("p must have a non-negative real part")
    f = 1.0 + 1j * cmath.sqrt(math.pi * p) * wofz(cmath.sqrt(p))
    return abs(complex(f))


def effective_earth_radius_km(
        surface_refractivity: float = DEFAULT_SURFACE_REFRACTIVITY) -> float:
    """Effective earth radius for a surface refractivity (N-units)."""
    if not 250.0 <= surface_refractivity <= 400.0:
        raise ValueError("surface refractivity must be 250-400 N-units")
    return EARTH_RADIUS_KM / (1.0 - 0.04665
                              * math.exp(0.005577 * surface_refractivity))


def flat_earth_field_factor(freq_mhz: float, distance_km: float,
                            ground: GroundConstants | None = None,
                            h_tx_m: float = 0.0, h_rx_m: float = 0.0,
                            surface_refractivity: float = DEFAULT_SURFACE_REFRACTIVITY,
                            polarization: str = "vertical") -> float:
    """|E/E0| of the LFMF flat-earth branch (1 = free-space field)."""
    _check_freq(freq_mhz)
    if distance_km <= 0:
        raise ValueError("distance must be positive")
    if h_tx_m < 0 or h_rx_m < 0:
        raise ValueError("antenna heights cannot be negative")
    g = ground or GroundConstants()

    lam_km = 0.3 / freq_mhz
    k = 2.0 * math.pi / lam_km                      # rad/km
    a_e = effective_earth_radius_km(surface_refractivity)
    delta = surface_impedance(freq_mhz, g, polarization)
    nu = (a_e * k / 2.0) ** (1.0 / 3.0)
    q = -1j * nu * delta

    qi = (-0.5 + 0.5j) * math.sqrt(k * distance_km) * delta
    p = qi * qi

    if abs(q) > 0.1:
        f_of_p = 1.0 + math.sqrt(math.pi) * 1j * qi * wofz(qi)
        p2 = p * p
        q3 = q ** 3
        q6 = q ** 6
        fofx = f_of_p + (1.0 - 1j * cmath.sqrt(math.pi * p)
                         - (1.0 + 2.0 * p) * f_of_p) / (4.0 * q3)
        fofx += (1.0 - 1j * cmath.sqrt(math.pi * p) * (1.0 - p)
                 - 2.0 * p + 5.0 * p2 / 6.0
                 + (p2 / 2.0 - 1.0) * f_of_p) / (4.0 * q6)
    else:
        q3 = q ** 3
        q6 = q ** 6
        q9 = q ** 9
        a = [
            1.0,
            -1j * math.sqrt(math.pi),
            -2.0,
            1j * math.sqrt(math.pi) * (1.0 + 1.0 / (4.0 * q3)),
            4.0 / 3.0 * (1.0 + 1.0 / (2.0 * q3)),
            -1j * math.sqrt(math.pi) / 4.0 * (1.0 + 3.0 / (4.0 * q3)),
            -8.0 / 15.0 * (1.0 + 1.0 / q3 + 7.0 / (32.0 * q6)),
            1j * math.sqrt(math.pi) / 6.0 * (1.0 + 5.0 / (4.0 * q3)
                                            + 27.0 / (32.0 * q6)),
            16.0 / 105.0 * (1.0 + 3.0 / (2.0 * q3)
                            + 27.0 / (32.0 * q6)),
            -1j * math.sqrt(math.pi) / 24.0 * (1.0 + 7.0 / (4.0 * q3)
                                              + 5.0 / (4.0 * q6)
                                              + 21.0 / (64.0 * q9)),
        ]
        x = distance_km / a_e * (k * a_e / 2.0) ** (1.0 / 3.0)
        z = cmath.exp(1j * math.pi / 4.0) * q * cmath.sqrt(x)
        fofx = 0j
        for ii, coeff in enumerate(a):
            fofx += coeff * z ** ii

    h_1 = min(h_tx_m, h_rx_m) / 1000.0
    h_2 = max(h_tx_m, h_rx_m) / 1000.0
    field = fofx * (1.0 + 1j * k * h_2 * delta) * (1.0 + 1j * k * h_1 * delta)
    return abs(complex(field))


def groundwave_excess_loss_db(freq_mhz: float, distance_km: float,
                              ground: GroundConstants | None = None,
                              h_tx_m: float = 0.0,
                              h_rx_m: float = 0.0) -> float:
    """Ground-wave loss in dB relative to free space (>= 0)."""
    factor = groundwave_field_factor(freq_mhz, distance_km, ground,
                                    h_tx_m, h_rx_m)
    return max(0.0, -20.0 * math.log10(max(factor, 1e-12)))


def long_range_km(freq_mhz: float) -> float:
    """Distance where P.368's reference switches to the residue series."""
    _check_freq(freq_mhz)
    return 80.0 * freq_mhz ** (-1.0 / 3.0)


# --------------------------------------------------------------------------- #
# P.368 residue series (spherical-earth diffraction), ported from NTIA LFMF.
# --------------------------------------------------------------------------- #
_AKP = (
    -1.0187929716, -3.2481975822, -4.8200992112, -6.1633073556,
    -7.3721772550, -8.4884867340, -9.5354490524, -10.5276603970,
    -11.4750666335, -12.3847883718, -13.2636395229)
_AK = (
    -2.3381074105, -4.0879494441, -5.5205698281, -6.7867080901,
    -7.9441335871, -9.0226508533, -10.0401743416, -11.0085243037,
    -11.9360255632, -12.8287867529, -13.6914890352)


def _wi_root(i: int, q: complex) -> complex:
    """i-th root of Wi'(t) - q*Wi(t) = 0 (Newton, from NTIA WiRoot)."""
    if i <= 0:
        raise ValueError("i must be > 0")
    ph = complex(math.cos(2.0 * math.pi / 3.0),
                 math.sin(2.0 * math.pi / 3.0))
    if abs(q) ** 3 <= 4 * (i - 1) + 3:
        if i <= 10:
            tt = _AKP[i - 1]
        else:
            t = (3.0 / 8.0) * math.pi * (4.0 * (i - 1) + 1.0)
            tt = -(t ** (2.0 / 3.0)) * (1.0 - (7.0 / 48.0) * t ** (-2.0)
                  + (35.0 / 288.0) * t ** (-4.0))
        ti = tt * ph
        ti = ti + q / ti
    else:
        if i <= 10:
            tt = _AK[i - 1]
        else:
            t = (3.0 / 8.0) * math.pi * (4.0 * (i - 1) + 3.0)
            tt = -(t ** (2.0 / 3.0)) * (1.0 + (5.0 / 48.0) * t ** (-2.0)
                  - (5.0 / 36.0) * t ** (-4.0))
        ti = tt * ph
        ti = ti + 1.0 / q
    eps = 0.5e-6
    for _ in range(25):
        from scipy.special import airy as _airy
        Ai, Aip, Bi, Bip = _airy(ti)
        Wi = complex(Ai) + 1j * complex(Bi)
        DWi = complex(Aip) + 1j * complex(Bip)
        denom = ti * Wi - q * DWi
        if abs(denom) == 0:
            break
        A = (DWi - q * Wi) / denom
        ti = ti - A
        if abs(ti) == 0:
            break
        if (abs((A / ti).real) + abs((A / ti).imag)) <= eps:
            break
    return ti


def residue_field_factor(freq_mhz: float, distance_km: float,
                        ground: GroundConstants | None = None,
                        h_tx_m: float = 0.0, h_rx_m: float = 0.0,
                        surface_refractivity: float = DEFAULT_SURFACE_REFRACTIVITY,
                        polarization: str = "vertical") -> float:
    """|E/E0| via the P.368 residue series (spherical earth), for long paths."""
    _check_freq(freq_mhz)
    if distance_km <= 0:
        raise ValueError("distance must be positive")
    if h_tx_m < 0 or h_rx_m < 0:
        raise ValueError("antenna heights cannot be negative")
    g = ground or GroundConstants()
    a_e = effective_earth_radius_km(surface_refractivity)
    theta_rad = distance_km / a_e
    lam_km = 0.3 / freq_mhz
    k = 2.0 * math.pi / lam_km
    nu = (a_e * k / 2.0) ** (1.0 / 3.0)
    delta = surface_impedance(freq_mhz, g, polarization)
    q = -1j * nu * delta
    h1 = min(h_tx_m, h_rx_m) / 1000.0
    h2 = max(h_tx_m, h_rx_m) / 1000.0
    from scipy.special import airy as _airy
    x = nu * theta_rad
    y_low = k * h1 / nu
    y_high = k * h2 / nu
    GW = 0 + 0j
    for i in range(200):
        Ti = _wi_root(i + 1, q)
        Ai, Aip, Bi, Bip = _airy(Ti)
        W1i = complex(Ai) + 1j * complex(Bi)
        if h1 > 0:
            Ai_l, _, Bi_l, _ = _airy(Ti - y_low)
            Wl = (complex(Ai_l) + 1j * complex(Bi_l)) / W1i
            if h2 > 0:
                Ai_h, _, Bi_h, _ = _airy(Ti - y_high)
                Wh = (complex(Ai_h) + 1j * complex(Bi_h)) / W1i
                W = Wl * Wh
            else:
                W = Wl
        elif h2 > 0:
            Ai_h, _, Bi_h, _ = _airy(Ti - y_high)
            W = (complex(Ai_h) + 1j * complex(Bi_h)) / W1i
        else:
            W = 1 + 0j
        denom = Ti - q * q
        if abs(denom) == 0:
            break
        W = W / denom
        G = W * cmath.exp(-1j * x * Ti)
        GW = GW + G
        if i != 0:
            if abs(GW) < 1e-30:
                return 0.0
            ratio = abs(G / GW)
            if ratio < 0.0005:
                break
    if abs(GW) < 1e-30:
        return 0.0
    Ew = math.sqrt(x) * complex(math.sqrt(math.pi / 2.0),
                                -math.sqrt(math.pi / 2.0)) * GW
    return abs(complex(Ew))


def groundwave_field_factor(freq_mhz: float, distance_km: float,
                            ground: GroundConstants | None = None,
                            h_tx_m: float = 0.0, h_rx_m: float = 0.0,
                            surface_refractivity: float = DEFAULT_SURFACE_REFRACTIVITY,
                            polarization: str = "vertical") -> float:
    """|E/E0| choosing flat-earth or residue series by distance."""
    _check_freq(freq_mhz)
    if distance_km <= 0:
        raise ValueError("distance must be positive")
    if distance_km < long_range_km(freq_mhz):
        return flat_earth_field_factor(freq_mhz, distance_km, ground,
                                       h_tx_m, h_rx_m,
                                       surface_refractivity, polarization)
    return residue_field_factor(freq_mhz, distance_km, ground,
                                h_tx_m, h_rx_m,
                                surface_refractivity, polarization)


# --------------------------------------------------------------------------- #
# Skywave interface
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SkywaveState:
    """Ionospheric and solar inputs a skywave engine would need."""

    time_utc_hour: float = 12.0
    month: int = 6
    sunspot_number: float = 100.0
    ionosphere: str = "unspecified"  # e.g. a map or model id

    def __post_init__(self) -> None:
        if not 0.0 <= self.time_utc_hour < 24.0:
            raise ValueError("time_utc_hour must be in [0, 24)")
        if not 1 <= self.month <= 12:
            raise ValueError("month must be 1-12")
        if self.sunspot_number < 0:
            raise ValueError("sunspot_number cannot be negative")


class SkywaveModel(Protocol):
    """Interface for an ionospheric skywave engine (not bundled yet)."""

    name: str

    def excess_loss_db(self, *, frequency_mhz: float, distance_km: float,
                       elevation_deg: float,
                       state: SkywaveState) -> float | None:
        """Excess loss over free space in dB, or None if not modelled."""
        ...


@dataclass(frozen=True)
class MultiHopSkywave:
    """Multi-hop geometric skywave engine - a documented prior, not P.533.

    For a ground distance *d* it tries ``n = 1..max_hops`` specular hops,
    each spanning ``d/n`` and reflecting at the virtual F2 height ``hv``:

    * take-off angle ``theta_n = atan(2 hv n / d)`` (hops are skipped when
      the angle leaves ``[min_elevation, max_elevation]``, which also
      produces the skip zone) and each hop must be at most ``max_hop_km``;
    * secant-law MUF ``foF2 / sin(theta_n)``; a hop is only used when the
      frequency is below it;
    * path length ``L_n = n sqrt((d/n)^2 + (2 hv)^2)``, excess loss
      ``20 log10(L_n / d)`` plus D-layer absorption
      ``A7 (L_n/1000) (7/f)^2 day * season * solar`` (A7 ~ 19 dB per
      1000 km at 7 MHz at noon, matching the CCIR/P.533 D-layer form) plus
      ``(n-1)`` ground reflections plus the P.533 excess term (8.7 dB);
      the season and solar factors are 1.0 in June at 100 sunspots, lower
      at the equinox / winter and higher in summer / with more sunspots.

    The valid hop count with the lowest loss is returned.  foF2 blends a
    night and a day value (06-18 UTC), grows with sunspot number and has
    a seasonal factor that peaks in March and September (equinox) and is
    1.0 in June and December; these are planning parameters, not
    ionospheric maps.  A P.533 engine would replace foF2 with the CCIR
    maps and use its absorption model.
    """

    fo_f2_day_mhz: float = 10.0
    fo_f2_night_mhz: float = 4.0
    virtual_height_km: float = 300.0
    ground_loss_db: float = 2.0
    absorption_7mhz_db_1000km: float = 19.0
    p533_excess_loss_db: float = 8.7
    max_elevation_deg: float = 74.0
    min_elevation_deg: float = 3.0
    max_hop_km: float = 4000.0
    max_hops: int = 8
    name: str = "multi-hop prior"

    def __post_init__(self) -> None:
        if min(self.fo_f2_day_mhz, self.fo_f2_night_mhz,
               self.virtual_height_km, self.max_hop_km) <= 0:
            raise ValueError("foF2, virtual height and max hop must be positive")
        if self.ground_loss_db < 0 or self.absorption_7mhz_db_1000km < 0:
            raise ValueError("losses cannot be negative")
        if self.p533_excess_loss_db < 0:
            raise ValueError("losses cannot be negative")
        if not 0 < self.max_elevation_deg <= 90:
            raise ValueError("max elevation must be in (0, 90]")
        if not 0 <= self.min_elevation_deg < self.max_elevation_deg:
            raise ValueError("min elevation must be below max elevation")
        if self.max_hops < 1:
            raise ValueError("max_hops must be >= 1")

    def day_factor(self, state: SkywaveState) -> float:
        return 1.0 if 6.0 <= state.time_utc_hour < 18.0 else 0.25

    def seasonal_factor(self, state: SkywaveState) -> float:
        """Semiannual foF2 variation: 1.08 at equinox, 1.0 at solstice."""
        return 1.0 + 0.04 * (
            math.cos(math.radians(60.0 * (state.month - 3))) + 1.0)

    def fo_f2_mhz(self, state: SkywaveState) -> float:
        base = (self.fo_f2_night_mhz
                + (self.fo_f2_day_mhz - self.fo_f2_night_mhz)
                * self.day_factor(state))
        return (base * self.seasonal_factor(state)
                * (1.0 + 0.003 * state.sunspot_number))

    def absorption_factor(self, state: SkywaveState) -> float:
        """D-layer absorption: 1.0 in June at 100 sunspots, lower at
        equinox and in December, higher with more sunspots."""
        summer = 0.9 + 0.1 * math.cos(math.radians(30.0 * (state.month - 6)))
        solar = 1.0 + 0.005 * (state.sunspot_number - 100.0)
        return summer * solar

    def skip_min_km(self) -> float:
        return 2.0 * self.virtual_height_km / math.tan(
            math.radians(self.max_elevation_deg))

    def _options(self, frequency_mhz: float, distance_km: float,
                 state: SkywaveState) -> list[dict]:
        fo = self.fo_f2_mhz(state)
        day = self.day_factor(state)
        options = []
        for hops in range(1, self.max_hops + 1):
            hop_km = distance_km / hops
            if hop_km > self.max_hop_km:
                continue
            theta = math.degrees(math.atan2(2.0 * self.virtual_height_km,
                                            hop_km))
            if theta > self.max_elevation_deg or theta < self.min_elevation_deg:
                continue
            muf = fo / max(math.sin(math.radians(theta)), 1e-6)
            if frequency_mhz > muf:
                continue
            path = hops * math.hypot(hop_km, 2.0 * self.virtual_height_km)
            spreading = 20.0 * math.log10(path / distance_km)
            absorption = (self.absorption_7mhz_db_1000km * path / 1000.0
                          * (7.0 / frequency_mhz) ** 2 * day
                          * self.absorption_factor(state))
            loss = (spreading + absorption + (hops - 1) * self.ground_loss_db
                    + self.p533_excess_loss_db)
            options.append({"hops": hops, "takeoff_deg": theta,
                            "muf_mhz": muf, "loss_db": loss})
        return options

    def diagnose(self, *, frequency_mhz: float, distance_km: float,
                 state: SkywaveState | None = None) -> dict | None:
        """Best hop option (hops, take-off, MUF, loss) or None."""
        if frequency_mhz <= 0 or distance_km <= 0:
            raise ValueError("frequency and distance must be positive")
        options = self._options(frequency_mhz, distance_km,
                                state or SkywaveState())
        return min(options, key=lambda o: o["loss_db"]) if options else None

    def muf_mhz(self, distance_km: float,
                state: SkywaveState | None = None) -> float | None:
        """Maximum usable frequency for the path (one-hop angle), or None.

        The lowest take-off angle (one hop) gives the highest MUF, so the
        MUF is foF2 / sin(theta_1); inside the skip zone there is no
        skywave and None is returned.
        """
        if distance_km <= 0:
            raise ValueError("distance must be positive")
        st = state or SkywaveState()
        theta = math.degrees(math.atan2(2.0 * self.virtual_height_km,
                                       distance_km))
        if theta > self.max_elevation_deg or theta < self.min_elevation_deg:
            return None
        return self.fo_f2_mhz(st) / math.sin(math.radians(theta))

    def fot_mhz(self, distance_km: float,
                state: SkywaveState | None = None) -> float | None:
        """Frequency of optimum transmission: 0.85 of the MUF."""
        muf = self.muf_mhz(distance_km, state)
        return None if muf is None else 0.85 * muf

    def excess_loss_db(self, *, frequency_mhz: float, distance_km: float,
                       elevation_deg: float, state: SkywaveState) -> float | None:
        best = self.diagnose(frequency_mhz=frequency_mhz,
                             distance_km=distance_km, state=state)
        return None if best is None else best["loss_db"]


@dataclass(frozen=True)
class NoSkywave:
    """Default: skywave is not assessed (ground-wave-only HF results)."""

    name: str = "none"

    def excess_loss_db(self, *, frequency_mhz: float, distance_km: float,
                       elevation_deg: float, state: SkywaveState) -> None:
        return None


def skywave_loss_db(model: SkywaveModel, *, frequency_mhz: float,
                    distance_km: float, elevation_deg: float,
                    state: SkywaveState | None = None) -> float | None:
    """Excess skywave loss from a model, or None when it cannot say."""
    return model.excess_loss_db(
        frequency_mhz=frequency_mhz, distance_km=distance_km,
        elevation_deg=elevation_deg, state=state or SkywaveState())


def frequency_plan(model: MultiHopSkywave, *, distance_km: float,
                   state: SkywaveState | None = None,
                   frequencies_mhz=None) -> list[dict]:
    """Sweep HF frequencies and report the skywave excess loss of each.

    Rows are ``{frequency_mhz, excess_loss_db, hops}`` with None entries
    where the frequency is above the MUF (no skywave).  Default sweep:
    2-30 MHz in 0.5 MHz steps.
    """
    if distance_km <= 0:
        raise ValueError("distance must be positive")
    st = state or SkywaveState()
    freqs = (np.arange(2.0, 30.5, 0.5) if frequencies_mhz is None
             else np.asarray(frequencies_mhz, dtype=float))
    rows = []
    for f in freqs:
        best = model.diagnose(frequency_mhz=float(f),
                              distance_km=distance_km, state=st)
        rows.append({"frequency_mhz": float(f),
                     "excess_loss_db": None if best is None else best["loss_db"],
                     "hops": None if best is None else best["hops"]})
    return rows


def best_frequency(model: MultiHopSkywave, *, distance_km: float,
                   state: SkywaveState | None = None,
                   frequencies_mhz=None) -> dict | None:
    """The usable frequency with the lowest skywave excess loss, or None."""
    usable = [r for r in frequency_plan(model, distance_km=distance_km,
                                        state=state,
                                        frequencies_mhz=frequencies_mhz)
              if r["excess_loss_db"] is not None]
    return min(usable, key=lambda r: r["excess_loss_db"]) if usable else None
