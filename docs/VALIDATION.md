# Models and validation

Every propagation model is a documented ITU-R (or explicitly labelled
non-standard) approximation. This page says what is modelled, how it was
checked, and what is known to be missing.

## Mechanisms

| Mechanism | Model | Validation |
|---|---|---|
| Diffraction, single edge | ITU-R P.526 J(v) closed form | within 0.5 dB of the exact complex Fresnel integral (P.526 eq. 30) for v in [-0.5, 4] |
| Multi-edge diffraction | Deygout dominant edge, Bullington equivalent edge, P.526 §4.3 double edge | reference J values, symmetry, edge cap, single-edge analytic case; recursion only past real obstructions |
| Earth curvature | bulge `d1*d2/(12.74*k)`, k = 4/3 and 1 | geometry tests on a 50 km path |
| Free-space + budget | FSPL 32.44 + 20log(d_km) + 20log(f_MHz), one-way link budget | hand-computed references (300 MHz at 1 km = 81.98 dB) |
| Clutter | ITU-R P.2108 §3.2 terrestrial (Q^-1 from the stdlib) | hand-computed anchors at 1 GHz; stated range 0.5-67 GHz - HF/VHF are extrapolations |
| Building entry | ITU-R P.2109-2 eqs. (1)-(10) | hand-computed anchors 14.31 / 31.01 dB at 1 GHz, p = 0.5 |
| Vegetation | ITU-R P.833-10 §2.1 woodland attenuation | Table 1 values, log-log interpolation; outside 105.9-2 117.5 MHz is an extrapolation |
| HF ground wave | ITU-R P.368 method, port of the NTIA LFMF reference implementation | matches NTIA LFMF to 0.05 dB: flat-earth cases (e.g. 7 MHz/30 km over land = 47.67 dB) and residue-series cases (e.g. 7 MHz/500 km = 125.618 dB) |
| HF skywave | multi-hop prior: secant-law MUF, D-layer absorption, ground reflections - **not** P.533 | pinned MUF/absorption references; explicitly a planning prior |
| foF2 and geomagnetic field | CCIR/URSI maps (REDMAP blending), VERSY, VIRTIM, MAGFIN, MAGVAR | cross-checked against a reference voacapl v0.7.7 build to float32 precision (G functions to 6e-7; GAMMA(4) 10.73025 vs 10.73024940) |
| Buildings | explicit OSM height raster merged into the DEM | compared with/without buildings; Copernicus GLO-30 is already a DSM, so the result is an upper bound |
| Terrain | Copernicus GLO-30, 30 m | planning-grade, not survey truth |

## Measurement-driven calibration

`tools/ntia_validate.py` runs the diffraction engine over the terrain profiles of
the NTIA legacy VHF/UHF measurements and writes residuals (measured excess loss
minus predicted excess loss):

- 6 975 comparisons over 0.5-80.8 km in plains, hills and mountains;
- median residual **+22.8 dB** - diffraction-only is optimistic, because the
  measurement includes vegetation, clutter and other mechanisms the model
  does not;
- a fitted calibration of **+13.15 dB offset** and **+5.89 dB/decade** slope
  (`data/calibration_ntia.json`).

The residual mixes several unmodelled effects, so it calibrates the average,
not each mechanism. Apply it with `analyse_link(..., calibration_db=...)` or
`tools/profile.py --calibration`.

## Known limits (prototype)

- No corrected multi-edge model and no rounded-obstacle loss.
- Skywave is a prior, not P.533; the full field-strength method is still open.
- No troposcatter, multipath or interference modelling.
- P.2108 §3.3 (Earth-space/aeronautical clutter) and the P.833 canopy
  scattering model are not implemented.
- Buildings on top of the Copernicus DSM can double count.
- Antenna patterns are analytic or gridded; no near-field or mutual coupling.
- The DEM is 30 m planning-grade; results are not survey truth.

## Reproduce

```powershell
python -m unittest discover -s tests -v

# measurement residuals and calibration (needs the NTIA archives in data/ntia/)
python tools\ntia_validate.py --set MT,OH,PL --out data\ntia_residuals.csv
python tools\calibrate.py data\ntia_residuals.csv --out data\calibration_ntia.json
```
