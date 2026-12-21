"""CCIR/URSI foF2 map data, ported from the open-source voacapl.

The ionospheric maps that VOACAP (and ITU-R P.533) use are distributed as
plain-text coefficient tables:

* ``fof2CCIR.asc`` / ``fof2URSI.asc`` - 12 monthly blocks of
  ``XF2COF(13, 76, 2)``: a Fourier series in magnetic dip and longitude,
  stored Fortran-order for the low and high sunspot-number maps;
* ``coeffMM.asc`` - the remaining monthly coefficients, including the
  ``IKIM(10, 6)`` series limits.

This module loads them and reproduces REDMAP's sunspot-number blending:

    F2COF = (XF2COF[..., 0] * (100 - SSN) + XF2COF[..., 1] * SSN) / 100

The geographic synthesis (VERSY), local-time variation (VIRTIM), the
Jensen-Cain magnetic field (MAGFIN) and the Rawer dip angle (MAGVAR) are
ported below and cross-checked against a reference voacapl build (PLAN.md
4.2g).  The full P.533 field-strength method is still open.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

_NUMBER = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eEdD][-+]?\d+)?")
_MONTH = re.compile(r"^(?:month\s*=\s*)?(\d{1,2})$")


def _numbers(line: str) -> list[float]:
    return [float(tok.replace("d", "e").replace("D", "e"))
            for tok in _NUMBER.findall(line)]


def load_fof2_maps(path: str | Path) -> np.ndarray:
    """Read a ``fof2CCIR.asc``-style file into ``(12, 13, 76, 2)``.

    Month blocks are Fortran-ordered ``XF2COF(13, 76, 2)``.
    """
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    blocks: list[np.ndarray] = []
    month_seen = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        marker = _MONTH.match(line.strip())
        if marker:
            month = int(marker.group(1))
            if month != month_seen + 1:
                raise ValueError(f"month record {month} out of order")
            values: list[float] = []
            j = i + 1
            while j < len(lines) and len(values) < 13 * 76 * 2:
                if _MONTH.match(lines[j].strip()):
                    break
                values.extend(_numbers(lines[j]))
                j += 1
            if len(values) != 13 * 76 * 2:
                raise ValueError(
                    f"month {month}: expected 1976 values, got {len(values)}")
            blocks.append(np.array(values).reshape(13, 76, 2, order="F"))
            month_seen += 1
            i = j
            continue
        i += 1
    if month_seen != 12:
        raise ValueError(f"expected 12 month blocks, got {month_seen}")
    return np.stack(blocks)  # (12, 13, 76, 2)


def load_ikim(path: str | Path) -> np.ndarray:
    """Read the ``IKIM(10, 6)`` series limits from a ``coeffMM.asc`` file."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith("IKIM"):
            values: list[int] = []
            j = i + 1
            while j < len(lines) and len(values) < 60:
                values.extend(int(v) for v in _numbers(lines[j]))
                j += 1
            if len(values) < 60:
                raise ValueError("IKIM table is truncated")
            return np.array(values[:60], dtype=int).reshape(10, 6, order="F")
    raise ValueError("no IKIM table in the file")


def blend_ssn(maps: np.ndarray, month: int, ssn: float) -> np.ndarray:
    """REDMAP's sunspot blending for one month -> ``(13, 76)``.

    *month* is 1-12, *ssn* the sunspot number (0-100 for the stored maps;
    values outside that range extrapolate, as the original does).
    """
    m = np.asarray(maps, dtype=float)
    if m.ndim != 4 or m.shape[1:] != (13, 76, 2):
        raise ValueError("maps must have shape (12, 13, 76, 2)")
    if not 1 <= month <= 12:
        raise ValueError("month must be 1-12")
    low, high = m[month - 1, :, :, 0], m[month - 1, :, :, 1]
    return (low * (100.0 - ssn) + high * ssn) / 100.0


_IC = (1, 56, 117, 172, 248, 297)  # coefficient offsets per parameter


def versy_g(ikim: np.ndarray, clat: float, clong: float, gmdip: float,
            iz: int, n_terms: int) -> np.ndarray:
    """Geographic coordinate functions G of VERSY, for one parameter.

    *ikim* is the ``(10, 6)`` series limit table, *clat*/*clong*/*gmdip* in
    radians, *iz* the parameter (1-based: 4-5 are F2, 6 regular E) and
    *n_terms* the number of G terms used by the caller's coefficient
    vector.  A direct transcription of the Fortran loop, including its
    arithmetic IF branches.
    """
    k_tab = np.asarray(ikim, dtype=int)
    if k_tab.shape != (10, 6):
        raise ValueError("ikim must have shape (10, 6)")
    if not 1 <= iz <= 6:
        raise ValueError("iz must be 1-6")
    if n_terms < 1:
        raise ValueError("n_terms must be positive")
    if iz == 6:
        x = clat
    else:
        x = gmdip
    c360 = 2.0 * np.pi
    clg = c360 + clong if clong < 0 else clong
    gob = np.cos(clat)
    y = clg
    g = np.zeros(76)
    sx = np.sin(x)
    g[0] = 1.0
    g[1] = sx
    k = int(k_tab[0, iz - 1])
    if k >= 2:
        for ka in range(2, k + 1):
            g[ka] = sx * g[ka - 1]
    kdif = int(k_tab[1, iz - 1]) - k
    if kdif != 0:
        jg = 1
        cx = gob
        t = y
        while True:
            kk = int(k_tab[jg - 1, iz - 1]) + 4
            g[kk - 3] = cx * np.cos(t)
            g[kk - 2] = cx * np.sin(t)
            lo = int(k_tab[jg, iz - 1])
            if kdif != 2 and lo >= kk:
                for ka in range(kk, lo + 1, 2):
                    if ka <= lo:
                        g[ka - 1] = sx * g[ka - 3]
                    g[ka] = sx * g[ka - 2]
            if jg == 8:
                break
            kdif = int(k_tab[jg + 1, iz - 1]) - lo
            if kdif == 0:
                break
            cx = cx * gob
            jg += 1
            t = jg * y
    return g[:n_terms]


def versy_gamma(ikim: np.ndarray, ab: np.ndarray, clat: float, clong: float,
                gmdip: float, iz: int) -> float:
    """The Fourier sum GAMMA for one parameter: ``sum AB * G`` (VERSY)."""
    a = np.asarray(ab, dtype=float)
    if a.ndim != 1 or a.size < _IC[-1]:
        raise ValueError("ab must hold at least 297 coefficients")
    n_terms = int(np.asarray(ikim, dtype=int)[8, iz - 1]) + 1
    g = versy_g(ikim, clat, clong, gmdip, iz, n_terms)
    base = _IC[iz - 1] - 1
    return float(np.dot(a[base:base + n_terms], g))


# COFION block starts and the second dimension of each coefficient array,
# from voacapw.for: IIA = (1,276,703,978,1966,2407), IIB = (5,7,5,13,9,9)
_COFION_OFFSETS = (1, 276, 703, 978, 1966, 2407)
_COFION_STRIDES = (5, 7, 5, 13, 9, 9)
_COFION_SIZE = 2604


def time_harmonics(gmt_hours: float, n: int = 8) -> tuple[np.ndarray, np.ndarray]:
    """Cosine/sine of ``n`` harmonics of the local-time angle (VIRTIM).

    The angle is ``(15 GMT - 180)`` degrees, so noon UTC is zero phase.
    """
    if not 0.0 <= gmt_hours < 24.0:
        raise ValueError("gmt_hours must be in [0, 24)")
    if n < 1:
        raise ValueError("n must be positive")
    t = np.radians(15.0 * gmt_hours - 180.0)
    c = np.empty(n)
    s = np.empty(n)
    c[0], s[0] = np.cos(t), np.sin(t)
    for jb in range(1, n):
        c[jb] = c[0] * c[jb - 1] - s[0] * s[jb - 1]
        s[jb] = c[0] * s[jb - 1] + s[0] * c[jb - 1]
    return c, s


def virtim_ab(cofion: np.ndarray, ikim: np.ndarray,
              gmt_hours: float) -> np.ndarray:
    """VIRTIM: the 318 Fourier coefficients in AB at one GMT hour.

    *cofion* is the 2 604-element coefficient vector (the common-block
    concatenation of ESLCOF, ESMCOF, ESUCOF, F2COF, FM3COF, ERCOF in
    Fortran order), *ikim* the ``(10, 6)`` limits.
    """
    cof = np.asarray(cofion, dtype=float)
    if cof.shape != (_COFION_SIZE,):
        raise ValueError(f"cofion must have {_COFION_SIZE} elements")
    k_tab = np.asarray(ikim, dtype=int)
    if k_tab.shape != (10, 6):
        raise ValueError("ikim must have shape (10, 6)")
    c, s = time_harmonics(gmt_hours)
    ab = np.zeros(318)
    for iz in range(1, 7):
        n_time = int(k_tab[9, iz - 1])
        n_geo = int(k_tab[8, iz - 1]) + 1
        base_ab = _IC[iz - 1] - 1
        base_co = _COFION_OFFSETS[iz - 1] - 1
        stride = _COFION_STRIDES[iz - 1]
        for jb in range(1, n_geo + 1):
            isub = base_co + (jb - 1) * stride
            val = cof[isub]
            for ka in range(1, n_time + 1):
                val += (s[ka - 1] * cof[isub + 2 * ka - 1]
                        + c[ka - 1] * cof[isub + 2 * ka])
            ab[base_ab + jb - 1] = val
    return ab


# --------------------------------------------------------------------------- #
# Geomagnetic field: a port of voacapl MAGFIN (Jensen & Cain, epoch 1960)
# --------------------------------------------------------------------------- #
_MAG_CT = np.array([
    0.0, 0.0, .33333333, .26666667, .25714286, .25396825, .25252525,
    0.0, 0.0, 0.0, .2, .22857142, .23809523, .24242424,
    0.0, 0.0, 0.0, 0.0, .14285714, .19047619, .21212121,
    0.0, 0.0, 0.0, 0.0, 0.0, .11111111, .16161616,
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, .09090909,
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
]).reshape(7, 7, order="F")
_MAG_G = np.array([
    0.0, .304112, .024035, -.031518, -.041794, .016256, -.019523,
    0.0, .021474, -.051253, .062130, -.045298, -.034407, -.004853,
    0.0, 0.0, -.013381, -.024898, -.021795, -.019447, .003212,
    0.0, 0.0, 0.0, -.006496, .007008, -.000608, .021413,
    0.0, 0.0, 0.0, 0.0, -.002044, .002775, .001051,
    0.0, 0.0, 0.0, 0.0, 0.0, .000697, .000227,
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, .001115,
]).reshape(7, 7, order="F")
_MAG_H = np.array([
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -.057989, .033124,
    .014870, -.011825, -.000796, -.005758,
    0.0, 0.0, -.001579, -.004075, .010006, -.002, -.008735,
    0.0, 0.0, 0.0, .00021, .00043, .004597, -.003406,
    0.0, 0.0, 0.0, 0.0, .001385, .002421, -.000118,
    0.0, 0.0, 0.0, 0.0, 0.0, -.001218, -.001116,
    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -.000325,
]).reshape(7, 7, order="F")
_MAG_RD = 1.56905124    # geomagnetic pole latitude (rad)
_MAG_HC = 6371200.0    # earth radius used by the model (m)


def magnetic_field(lat_rad: float, lon_rad: float,
                   height_m: float = 300_000.0) -> tuple[float, float, float]:
    """Magnetic field vector (up, north, east) in the model's units (MAGFIN).

    Left-handed geographic frame; *lon_rad* is 0-2pi east, *lat_rad* north.
    """
    p1, p2 = float(lat_rad), float(lon_rad)
    if p1 > _MAG_RD:
        p1, p2 = _MAG_RD, 0.0
    elif p1 < -_MAG_RD:
        p1, p2 = -_MAG_RD, 0.0
    phi = p2
    ar = _MAG_HC / (_MAG_HC + height_m)
    c = np.sin(p1)
    s = np.sqrt(max(1.0 - c * c, 0.0))

    p = np.zeros((7, 7))
    dp = np.zeros((7, 7))
    p[0, 0] = 1.0
    sp = np.zeros(7)
    cp = np.zeros(7)
    cp[0] = 1.0
    aor = np.zeros(7)
    sp[1] = np.sin(phi)
    cp[1] = np.cos(phi)
    aor[0] = ar * ar
    aor[1] = aor[0] * ar
    for m in range(3, 8):
        sp[m - 1] = sp[1] * cp[m - 2] + cp[1] * sp[m - 2]
        cp[m - 1] = cp[1] * cp[m - 2] - sp[1] * sp[m - 2]
        aor[m - 1] = ar * aor[m - 2]

    bv = bn = bphi = 0.0
    for n in range(2, 8):
        fn = float(n)
        sumr = sumt = sump = 0.0
        for m in range(1, n + 1):
            if n == m:
                p[n - 1, n - 1] = s * p[n - 2, n - 2]
                dp[n - 1, n - 1] = (s * dp[n - 2, n - 2]
                                   + c * p[n - 2, n - 2])
            elif n == 2 and m == 1:
                p[1, 0] = c
                dp[1, 0] = -s
            else:
                p[n - 1, m - 1] = (c * p[n - 2, m - 1]
                                  - _MAG_CT[n - 1, m - 1] * p[n - 3, m - 1])
                dp[n - 1, m - 1] = (c * dp[n - 2, m - 1]
                                   - s * p[n - 2, m - 1]
                                   - _MAG_CT[n - 1, m - 1] * dp[n - 3, m - 1])
            fm = float(m - 1)
            ts = _MAG_G[n - 1, m - 1] * cp[m - 1] + _MAG_H[n - 1, m - 1] * sp[m - 1]
            sumr += p[n - 1, m - 1] * ts
            sumt += dp[n - 1, m - 1] * ts
            sump += fm * p[n - 1, m - 1] * (
                -_MAG_G[n - 1, m - 1] * sp[m - 1]
                + _MAG_H[n - 1, m - 1] * cp[m - 1])
        bv += aor[n - 1] * fn * sumr
        bn -= aor[n - 1] * sumt
        bphi -= aor[n - 1] * sump
    return -bv, bn, -bphi / s


def magnetic_dip(lat_rad: float, lon_rad: float,
                 height_m: float = 300_000.0) -> float:
    """Rawer magnetic dip angle (rad) - a port of voacapl MAGVAR."""
    up, north, east = magnetic_field(lat_rad, lon_rad, height_m)
    tmp = north * north + east * east
    gob = max(np.cos(lat_rad), 1e-6)
    return float(np.arctan(np.arctan(-up / np.sqrt(tmp)) / np.sqrt(gob)))


def gyrofrequency_mhz(lat_rad: float, lon_rad: float,
                      height_m: float = 300_000.0) -> float:
    """Electron gyrofrequency (MHz): 2.8 times the field magnitude."""
    up, north, east = magnetic_field(lat_rad, lon_rad, height_m)
    return 2.8 * float(np.sqrt(up * up + north * north + east * east))
