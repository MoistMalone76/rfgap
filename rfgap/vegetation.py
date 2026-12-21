"""Attenuation in vegetation: ITU-R P.833-10 section 2.1.

For a terrestrial path with one terminal inside woodland the excess
attenuation is

    A_ev = A_m [1 - exp(-d gamma / A_m)]        (equation 1)

with *d* the path length inside the vegetation (m), *gamma* the specific
attenuation (dB/m) and *A_m* the maximum attenuation (dB).

Measured values from P.833-10 Table 1 (mixed woodland, 105.9-2 117.5 MHz)
are interpolated log-log in frequency; outside that span the nearest value
is used, which is an extrapolation (especially below 106 MHz) and is
labelled approximate by the recommendation itself.

Not implemented: the RET canopy-scattering model of P.833 section 3.2.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# frequency (MHz), specific attenuation (dB/m), maximum attenuation (dB)
_TABLE = (
    (105.9, 0.04, 9.4),
    (466.475, 0.12, 18.0),
    (949.0, 0.17, 26.5),
    (1852.2, 0.30, 29.0),
    (2117.5, 0.34, 34.1),
)


def woodland_defaults(freq_mhz: float) -> tuple[float, float]:
    """(gamma dB/m, A_m dB) for mixed woodland at a frequency."""
    if freq_mhz <= 0:
        raise ValueError("frequency must be positive")
    if freq_mhz <= _TABLE[0][0]:
        return _TABLE[0][1], _TABLE[0][2]
    if freq_mhz >= _TABLE[-1][0]:
        return _TABLE[-1][1], _TABLE[-1][2]
    for (f0, g0, a0), (f1, g1, a1) in zip(_TABLE, _TABLE[1:]):
        if f0 <= freq_mhz <= f1:
            t = math.log(freq_mhz / f0) / math.log(f1 / f0)
            return (math.exp(math.log(g0) + t * math.log(g1 / g0)),
                    math.exp(math.log(a0) + t * math.log(a1 / a0)))
    raise AssertionError("unreachable")  # pragma: no cover


@dataclass(frozen=True)
class Vegetation:
    """One vegetation layer: depth in metres, optional measured constants."""

    depth_m: float
    gamma_db_m: float | None = None
    max_db: float | None = None

    def __post_init__(self) -> None:
        if self.depth_m < 0:
            raise ValueError("depth cannot be negative")
        if self.gamma_db_m is not None and self.gamma_db_m <= 0:
            raise ValueError("gamma must be positive")
        if self.max_db is not None and self.max_db <= 0:
            raise ValueError("maximum attenuation must be positive")

    def loss_db(self, freq_mhz: float) -> float:
        gamma, a_max = woodland_defaults(freq_mhz)
        if self.gamma_db_m is not None:
            gamma = self.gamma_db_m
        if self.max_db is not None:
            a_max = self.max_db
        if self.depth_m == 0:
            return 0.0
        return a_max * (1.0 - math.exp(-self.depth_m * gamma / a_max))
