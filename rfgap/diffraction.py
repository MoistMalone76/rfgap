"""Diffraction prototype for rfgap.

Implements the ITU-R P.526 knife-edge model and two multi-edge
approximations on a terrain profile:

* :func:`knife_edge_loss_db` - J(v), the P.526 single-edge loss;
* :func:`diffraction_loss_db` with ``method="deygout"`` - recursive
  dominant-edge method (main edge, then the strongest edge on each side);
* :func:`diffraction_loss_db` with ``method="bullington"`` - equivalent
  single edge from the steepest rays at each end.

The excess loss is added to free-space path loss by the caller.  Earth
curvature is applied to the profile when ``k`` is given (k = 4/3 is the
standard atmosphere); the bulge constant (12.74) is the same one adsim
uses in ``adsim/radio.py``.

Only geometry and diffraction loss are modelled: no vegetation, clutter,
antenna patterns or HF skywave.  See PLAN.md.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

K_STANDARD = 4.0 / 3.0
EARTH_BULGE_CONST = 12.74  # bulge_m = d1_km * d2_km / (12.74 * k)
SPEED_OF_LIGHT_M_S = 299_792_458.0


def wavelength_m(freq_mhz: float) -> float:
    """Wavelength in metres for a frequency in MHz."""
    if freq_mhz <= 0:
        raise ValueError("frequency_mhz must be positive")
    return SPEED_OF_LIGHT_M_S / (freq_mhz * 1e6)


def earth_bulge_m(d1_m, d2_m, k: float = K_STANDARD):
    """Curvature drop (m) at a point d1 from the tx and d2 from the rx."""
    if k <= 0:
        raise ValueError("k must be positive")
    d1_km = np.asarray(d1_m, dtype=float) / 1000.0
    d2_km = np.asarray(d2_m, dtype=float) / 1000.0
    out = d1_km * d2_km / (EARTH_BULGE_CONST * k)
    return float(out) if out.ndim == 0 else out


def fresnel_v(h_m, d1_m, d2_m, freq_mhz):
    """Fresnel diffraction parameter v.

    *h_m* is the obstacle height above the tx-rx line in metres (positive
    when it blocks), *d1_m*/*d2_m* the distances from the obstacle to each
    end in metres.  Endpoints (d = 0) return -inf: the antenna itself is
    never an obstacle.
    """
    lam = wavelength_m(freq_mhz)
    h = np.asarray(h_m, dtype=float)
    d1 = np.asarray(d1_m, dtype=float)
    d2 = np.asarray(d2_m, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        val = h * np.sqrt(2.0 * (d1 + d2) / (lam * d1 * d2))
    val = np.where((d1 > 0) & (d2 > 0), val, -np.inf)
    return float(val) if np.ndim(val) == 0 else val


def knife_edge_loss_db(v):
    """ITU-R P.526 single knife-edge loss J(v) in dB (>= 0)."""
    if np.isscalar(v):
        v = float(v)  # type: ignore[arg-type]
        if v <= -0.78:
            return 0.0
        return 6.9 + 20.0 * math.log10(
            math.sqrt((v - 0.1) ** 2 + 1.0) + v - 0.1)
    v = np.asarray(v, dtype=float)
    out = np.zeros_like(v)
    mask = v > -0.78
    vv = v[mask]
    out[mask] = 6.9 + 20.0 * np.log10(
        np.sqrt((vv - 0.1) ** 2 + 1.0) + vv - 0.1)
    return out


@dataclass
class EdgeHit:
    """One diffracting edge found on the profile."""

    index: int
    v: float
    loss_db: float


@dataclass
class DiffractionResult:
    """Excess diffraction loss (dB) and the edges that produced it."""

    method: str
    excess_loss_db: float
    edges: list[EdgeHit] = field(default_factory=list)


@dataclass
class Profile:
    """Terrain profile between two antennas.

    *elevations_m* is the terrain (AMSL) sampled at a constant *step_m*.
    Antenna heights are AMSL.  With *k* set, earth curvature is added to
    the terrain before diffraction is computed.
    """

    elevations_m: np.ndarray
    step_m: float
    tx_alt_m: float
    rx_alt_m: float
    freq_mhz: float
    k: float | None = K_STANDARD

    def __post_init__(self) -> None:
        z = np.asarray(self.elevations_m, dtype=float)
        if z.ndim != 1 or z.size < 2:
            raise ValueError("elevations_m must be a 1-D array of 2+ samples")
        if self.step_m <= 0:
            raise ValueError("step_m must be positive")
        if self.freq_mhz <= 0:
            raise ValueError("freq_mhz must be positive")
        self.elevations_m = z

    @property
    def n(self) -> int:
        return int(self.elevations_m.size)

    @property
    def distance_m(self) -> float:
        return (self.n - 1) * self.step_m

    def distances_m(self) -> np.ndarray:
        return np.arange(self.n, dtype=float) * self.step_m

    def bulge_m(self) -> np.ndarray:
        if self.k is None:
            return np.zeros(self.n)
        d = self.distances_m()
        return np.asarray(earth_bulge_m(d, self.distance_m - d, self.k))

    def effective_m(self) -> np.ndarray:
        """Terrain plus earth curvature."""
        return self.elevations_m + self.bulge_m()

    def los_m(self) -> np.ndarray:
        d = self.distances_m()
        return self.tx_alt_m + (self.rx_alt_m - self.tx_alt_m) * d / self.distance_m

    def obstruction_m(self) -> np.ndarray:
        """Height of the effective terrain above the tx-rx line."""
        return self.effective_m() - self.los_m()

    def v_array(self) -> np.ndarray:
        d = self.distances_m()
        v = fresnel_v(self.obstruction_m(), d, self.distance_m - d,
                      self.freq_mhz)
        v[0] = v[-1] = -np.inf
        return v


class _Budget:
    def __init__(self, edges: int) -> None:
        self.left = edges


def _deygout(p: Profile, i0: int, i1: int, alt0: float, alt1: float,
             budget: _Budget, hits: list[EdgeHit]) -> float:
    if i1 - i0 < 2 or budget.left <= 0:
        return 0.0
    d = (np.arange(i1 - i0 + 1, dtype=float)) * p.step_m
    span = d[-1]
    z = p.effective_m()[i0:i1 + 1]
    los = alt0 + (alt1 - alt0) * d / span
    v = fresnel_v(z - los, d, span - d, p.freq_mhz)
    v[0] = v[-1] = -np.inf
    j = int(np.argmax(v))
    if not np.isfinite(v[j]) or v[j] <= -0.78:
        return 0.0
    budget.left -= 1
    loss = knife_edge_loss_db(float(v[j]))
    idx = i0 + j
    hits.append(EdgeHit(index=idx, v=float(v[j]), loss_db=float(loss)))
    peak = float(z[j])
    if peak - los[j] <= 0.0:
        # The edge is below the line of sight: count its partial-Fresnel
        # loss once and stop.  Recursing here would stack small losses on a
        # path that has no real obstruction (a known Deygout artefact).
        return loss
    return (loss
            + _deygout(p, i0, idx, alt0, peak, budget, hits)
            + _deygout(p, idx, i1, peak, alt1, budget, hits))


def _bullington(p: Profile, hits: list[EdgeHit]) -> float:
    d = p.distances_m()
    span = p.distance_m
    z = p.effective_m()
    with np.errstate(divide="ignore", invalid="ignore"):
        s_t = (z - p.tx_alt_m) / d
        s_r = (z - p.rx_alt_m) / (span - d)
    s_t[0] = -np.inf
    s_r[-1] = -np.inf
    slope_t = float(np.max(s_t))
    slope_r = float(np.max(s_r))
    if slope_t + slope_r <= 0.0:
        return 0.0
    d_int = (p.rx_alt_m - p.tx_alt_m + slope_r * span) / (slope_t + slope_r)
    d_int = float(min(max(d_int, 1e-9), span - 1e-9))
    y_int = p.tx_alt_m + slope_t * d_int
    los_int = p.tx_alt_m + (p.rx_alt_m - p.tx_alt_m) * d_int / span
    v = fresnel_v(y_int - los_int, d_int, span - d_int, p.freq_mhz)
    v = float(v)
    if not np.isfinite(v) or v <= -0.78:
        return 0.0
    loss = float(knife_edge_loss_db(v))
    hits.append(EdgeHit(index=int(round(d_int / p.step_m)), v=v, loss_db=loss))
    return loss


def _two_edge(p: Profile, hits: list[EdgeHit]) -> float:
    """ITU-R P.526 section 4.3 double isolated edges: L1 + L2 + Lc.

    L1 is the knife-edge loss from the transmitter to the second edge with
    the first edge as the obstacle, L2 the loss from the first edge to the
    receiver with the second edge as the obstacle, and Lc the separation
    correction ``10 log10(((a+b)(b+c)) / (b(a+b+c)))`` (equations 39-40).
    The recommendation states this is valid when L1 and L2 each exceed
    about 15 dB; the correction is clipped at zero.
    """
    z = p.effective_m()
    d = p.distances_m()
    span = p.distance_m
    v = p.v_array()
    h = p.obstruction_m()
    peaks = [i for i in range(1, p.n - 1)
             if h[i] > h[i - 1] and h[i] >= h[i + 1]
             and np.isfinite(v[i]) and v[i] > -0.78]
    edges = sorted(peaks, key=lambda i: v[i], reverse=True)[:2]
    if not edges:
        return 0.0
    if len(edges) == 1:
        loss = float(knife_edge_loss_db(float(v[edges[0]])))
        hits.append(EdgeHit(index=edges[0], v=float(v[edges[0]]),
                            loss_db=loss))
        return loss

    e1, e2 = sorted(edges)
    # first path: transmitter -> edge 2, obstructed by edge 1
    a = d[e1]
    b = d[e2] - d[e1]
    c = span - d[e2]
    los1 = p.tx_alt_m + (z[e2] - p.tx_alt_m) * a / (a + b)
    v1 = float(fresnel_v(z[e1] - los1, a, b, p.freq_mhz))
    l1 = float(knife_edge_loss_db(v1))
    # second path: edge 1 -> receiver, obstructed by edge 2
    los2 = z[e1] + (p.rx_alt_m - z[e1]) * b / (b + c)
    v2 = float(fresnel_v(z[e2] - los2, b, c, p.freq_mhz))
    l2 = float(knife_edge_loss_db(v2))
    lc = 10.0 * math.log10(((a + b) * (b + c)) / (b * (a + b + c)))
    hits.append(EdgeHit(index=e1, v=v1, loss_db=l1))
    hits.append(EdgeHit(index=e2, v=v2, loss_db=l2))
    return l1 + l2 + max(lc, 0.0)


def diffraction_loss_db(profile: Profile, method: str = "deygout",
                        max_edges: int = 3) -> DiffractionResult:
    """Excess diffraction loss over the profile.

    ``method`` is ``"deygout"`` (default), ``"bullington"`` or
    ``"two_edge"`` (P.526 section 4.3 double isolated edges).
    *max_edges* caps the number of edges Deygout may count.
    """
    if max_edges < 1:
        raise ValueError("max_edges must be >= 1")
    hits: list[EdgeHit] = []
    if method == "deygout":
        loss = _deygout(profile, 0, profile.n - 1, profile.tx_alt_m,
                        profile.rx_alt_m, _Budget(max_edges), hits)
    elif method == "bullington":
        loss = _bullington(profile, hits)
    elif method == "two_edge":
        loss = _two_edge(profile, hits)
    else:
        raise ValueError(f"unknown method: {method!r}")
    return DiffractionResult(method=method, excess_loss_db=float(loss),
                             edges=hits)
