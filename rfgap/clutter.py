"""Statistical clutter loss: ITU-R P.2108 section 3.2 (terrestrial paths).

``L_ctt`` is the additional loss not exceeded for *p*% of locations, added
to the basic transmission loss when the propagation model used does not
already account for clutter (our diffraction model does not).  The model is
for urban/suburban clutter with terminal heights well below the clutter
height (measurements used terminals up to 6 m).

Frequency range of the recommendation: 0.5-67 GHz.  Below 0.5 GHz (HF,
VHF and most UHF) the model is an extrapolation: it still runs, but callers
should say so in their notes.  Minimum path length 0.25 km for a correction
at one end, 1 km for both ends.

Not implemented here: section 3.3 (Earth-space / aeronautical clutter,
``L_ces``).  Air-target clutter is left for the HF/VHF air-path phase.

The companion model for indoor receivers, ITU-R P.2109 building entry loss,
is also here (see :func:`p2109_entry_loss_db`).
"""
from __future__ import annotations

import math
from statistics import NormalDist

MIN_FREQ_GHZ = 0.5
MAX_FREQ_GHZ = 67.0

BEL_MIN_FREQ_GHZ = 0.08
BEL_MAX_FREQ_GHZ = 100.0

# ITU-R P.2109-2 Table 1: r, s, t -> Lh; u, v -> sigma1; w, x -> mu2; y, z -> sigma2
BEL_COEFFICIENTS = {
    "traditional": dict(r=12.64, s=3.72, t=0.96, u=9.6, v=2.0,
                        w=9.1, x=-3.0, y=4.5, z=-2.0),
    "thermally-efficient": dict(r=28.19, s=-3.00, t=8.48, u=13.5, v=3.8,
                                w=27.8, x=-2.9, y=9.4, z=-2.1),
}


def in_frequency_range(freq_ghz: float) -> bool:
    """True when the P.2108 terrestrial model is inside its stated band."""
    return MIN_FREQ_GHZ <= freq_ghz <= MAX_FREQ_GHZ


def q_inverse(p: float) -> float:
    """Q^-1(p): inverse complementary standard normal CDF."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must be in (0, 1)")
    return NormalDist().inv_cdf(1.0 - p)


def p2108_terrestrial_loss_db(freq_ghz: float, distance_km: float,
                              p: float = 50.0) -> float:
    """Clutter loss (dB) not exceeded for *p*% of locations.

    *freq_ghz* in GHz, *distance_km* the total path length, *p* in (0, 100).
    The loss is capped at its value for 2 km, as the recommendation
    requires, and never goes below zero.
    """
    if freq_ghz <= 0 or distance_km <= 0:
        raise ValueError("frequency and distance must be positive")
    if not 0.0 < p < 100.0:
        raise ValueError("p must be in (0, 100)")

    f, d = float(freq_ghz), float(distance_km)
    # equation (4a), kept literal: -2 log10(10^(-5 log f - 12.5)) + 10^-16.5
    # (the second term is negligible; this equals 10 log10(f) + 25)
    l_l = (-2.0 * math.log10(10.0 ** (-5.0 * math.log10(f) - 12.5))
           + 10.0 ** -16.5)
    l_s = 32.98 + 23.9 * math.log10(d) + 3.0 * math.log10(f)  # (5a)

    w_l = 10.0 ** (-0.2 * l_l)
    w_s = 10.0 ** (-0.2 * l_s)
    sigma_cb = math.sqrt((4.0 ** 2 * w_l + 6.0 ** 2 * w_s) / (w_l + w_s))

    loss = -5.0 * math.log10(w_l + w_s) - sigma_cb * q_inverse(p / 100.0)
    if d > 2.0:
        loss = min(loss, p2108_terrestrial_loss_db(f, 2.0, p))  # (6)
    return max(loss, 0.0)


def p2109_entry_loss_db(freq_ghz: float, probability: float = 0.5,
                        elevation_deg: float = 0.0,
                        building: str = "traditional") -> float:
    """Building entry loss (dB) not exceeded for *probability*.

    ITU-R P.2109-2 equations (1)-(10): a mixture of two lognormal
    distributions plus a constant, for ``traditional`` or
    ``thermally-efficient`` buildings.  *probability* is 0-1 (not a
    percentage), *elevation_deg* is the elevation angle at the façade.
    Valid for about 0.08-100 GHz; validated for probability 0.01-0.99.
    """
    if freq_ghz <= 0:
        raise ValueError("frequency must be positive")
    if not 0.0 < probability < 1.0:
        raise ValueError("probability must be in (0, 1)")
    if building not in BEL_COEFFICIENTS:
        raise ValueError(f"building must be one of {sorted(BEL_COEFFICIENTS)}")
    c = BEL_COEFFICIENTS[building]
    lf = math.log10(freq_ghz)
    l_h = c["r"] + c["s"] * lf + c["t"] * lf * lf      # (9)
    l_e = 0.212 * abs(elevation_deg)                    # (10)
    mu1 = l_h + l_e                                    # (5)
    mu2 = c["w"] + c["x"] * lf                          # (6)
    sigma1 = c["u"] + c["v"] * lf                       # (7)
    sigma2 = c["y"] + c["z"] * lf                       # (8)
    finv = NormalDist().inv_cdf(probability)
    a = finv * sigma1 + mu1                             # (2)
    b = finv * sigma2 + mu2                             # (3)
    return 10.0 * math.log10(10.0 ** (0.1 * a) + 10.0 ** (0.1 * b)
                            + 10.0 ** (0.1 * -3.0))     # (1)
