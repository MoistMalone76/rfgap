# rfgap - RF coverage and terrain gap analysis

Development plan and work log for the prototype. Some entries reference the
author's local environment and internal validation runs; the released
documentation lives in `docs/`.

Status: working prototype across all phases, with the remaining HF skywave
and validation items listed below.
Progress (2026-12-22): 373 tests, all OK. HF skywave has ground-wave and
skywave toggles plus UTC hour, month and sunspot inputs in the API and
UI; skywave foF2, hop loss, absorption and MUF follow time, month and
sunspot number.
`POST /api/hf_plan` and the "Recommend HF frequency" button plan a usable
HF range and best frequency from the base and target positions.

A separate application that reuses proven parts of adsim
(`C:\Projects\Radar\adsim`) but targets radio links instead of radar
engagements: an antenna base at a known site, a target that is either
airborne or on the ground, and the terrain gaps between them, for HF, VHF
and UHF.

## Why a separate app

- adsim's engine is radar-centric (detection, Pk, engagements). RF links
  need a different budget, diffraction, vegetation/clutter and HF
  propagation.
- Reuse, not fork: the DEM pipeline, path geometry and UI patterns are
  taken deliberately and recorded here, so the two projects stay
  independent.

## Reused from adsim

| Feature | adsim source | How it is reused |
|---|---|---|
| Copernicus DEM cache, verification, multi-tile sampling | `adsim/terrain.py`, `adsim/ground.py`, `adsim/dem_tiles.py` | Import as a dependency or copy the module (Phase 2 decision) |
| Earth curvature and Fresnel geometry | `adsim/radio.py` | The bulge constant 12.74 is reused in `rfgap/diffraction.py` |
| Link budget (`RadioLink`) | `adsim/radio.py` | Extend with diffraction, vegetation and clutter |
| Radial viewshed / terrain mask | `adsim/terrain.py` `build_mask` | HF ground-wave siting and antenna placement |
| Altitude-true 3-D UI | `web/radar.js`, `adsim/api/server.py` | Pattern to follow for the RF view |
| Web map and offline assets | `web/` (MapLibre) | Copy the offline style approach |

## Decisions

- The engine is the single source of truth; the web UI only renders what
  the engine computes (adsim's rule, kept).
- All losses are planning-grade until measured data replaces them.
- Bands are explicit: HF 3-30 MHz, VHF 30-300 MHz, UHF 300-3000 MHz.
- Ground target: receiver at 2 m AGL by default. Air target: receiver at
  the target altitude AGL, configurable up to 10 km.
- HF is a separate propagation layer. The VHF/UHF line-of-sight +
  diffraction layer does not pretend to cover skywave.
- "Gap" means a cell whose predicted link margin is below the required
  threshold for the selected link, not merely "no line of sight".

## Phase 0 - Bootstrap

- [x] 0.1 New folder `C:\Projects\Radar\rfgap`, package `rfgap`, numpy only.
- [x] 0.2 `PLAN.md`, `README.md` and `requirements.txt`.

## Phase 1 - Diffraction prototype

- [x] 1.1 ITU-R P.526 knife-edge loss J(v).
- [x] 1.2 Deygout dominant-edge multi-edge approximation (main edge, then
      the strongest edge on each side, edge-capped).
- [x] 1.3 Bullington equivalent-edge method.
- [x] 1.4 Earth-curvature bulge on the profile (k = 4/3 and k = 1).
- [x] 1.5 Tests: reference J values, flat path, single edge vs analytic,
      symmetry, two edges >= dominant edge, edge cap, frequency ordering,
      curvature, endpoint handling.
- [x] 1.6 Recurse only past real obstructions (edge above the line of
      sight), so a clear path does not accumulate stacked Deygout losses.
      Test: `test_grazing_path_is_bounded`, `test_flat_path_has_no_loss`.
- [x] 1.7a Validate J(v) against the exact complex Fresnel integral
      (P.526 eq. 30): within 0.5 dB for v in [-0.5, 4]
      (`tests/test_diffraction.py`).
- [ ] 1.7b Compare against the published P.526 worked examples. The
      equations in P.526-16 are embedded images, so the text extraction
      could not recover the example values; acceptance stays 1 dB.
- [x] 1.8a P.526 §4.3 double isolated edges as `method="two_edge"`
      (equations 39-40: L1 + L2 + Lc, correction clipped at zero, peaks
      chosen as local obstruction maxima). Tests in
      `tests/test_diffraction.py`.
- [ ] 1.8b Rounded-obstacle loss (`T(m,n)` in §4.2) - the equations are
      image-only in P.526-16 and need extraction.

## Phase 2 - Path loss and link budget

- [x] 2.1 Link layer (`rfgap/link.py`): radio power, tx/rx antenna gain,
      system loss, bandwidth/noise figure/required SNR, tx antenna height,
      and target height (ground station at 2 m AGL, air target up to
      10 km AGL). Tests in `tests/test_link.py`.
- [x] 2.2 Combined loss = free-space + diffraction, with receiver margin
      and solid/marginal/no-link status.
- [x] 2.3 Antenna patterns (`rfgap/antenna.py`): isotropic, vertical
      monopole (elevation roll-off), directional panel (beamwidths and
      front-to-back), and a custom dBi grid with bilinear interpolation and
      azimuth wrap. Tests in `tests/test_antenna.py`.
- [x] 2.4 Building-height surface layer (`rfgap/surface.py`): height
      raster, bilinear sampling, pure-numpy polygon rasterisation,
      GeoTIFF/npz I/O, and merge with terrain in ``agl`` or ``absolute``
      mode. Tests in `tests/test_surface.py`.
- [x] 2.5 DEM pipeline wired: `rfgap/dem.py` reads the shared adsim
      Copernicus tile cache by default (`RFGAP_DEM_DIR` overrides), with a
      1-degree tile index and vectorised lookup. Tests in `tests/test_dem.py`.
- [x] 2.6 OSM building heights and a site comparison:
      `tools/build_osm_heights.py` (Overpass footprints, height/levels or
      an 8 m default) and `tools/compare_buildings.py` (same site with and
      without buildings, ground and air target). First KL run: ground
      target diffraction 3.8 -> 12.9 dB on a building-crossing path,
      air target unchanged at 0 dB.
- [x] 2.7 Statistical clutter: ITU-R P.2108 section 3.2 (terrestrial)
      in `rfgap/clutter.py`, with Q^-1 from the standard library only.
      Note: P.2108 is clutter loss; P.2109 is building entry loss (BEL),
      still open. Validated for 0.5-67 GHz: HF/VHF runs are labelled
      extrapolations. Section 3.3 (Earth-space/aeronautical) is not
      implemented. Tests in `tests/test_clutter.py`.
- [x] 2.8 Building entry loss: ITU-R P.2109-2 equations (1)-(10) in
      `rfgap/clutter.py` (`p2109_entry_loss_db`), for traditional and
      thermally-efficient buildings; wired into `analyse_link(..., bel_p=,
      building=)`. Tests: hand-computed anchors 14.31 / 31.01 dB at 1 GHz.
- [x] 2.9 CLI profile (`tools/profile.py` + `rfgap/render.py`): one-path
      text profile with the ASCII terrain/LOS sketch, diffracting edges,
      the loss budget and an optional CSV export. Tests in
      `tests/test_render.py`.
- [x] 2.10 Vegetation attenuation (ITU-R P.833-10 section 2.1):
      `A_ev = A_m (1 - exp(-d gamma / A_m))` with the Table 1 woodland
      values interpolated log-log in frequency, wired into
      `analyse_link(vegetation=)` (`rfgap/vegetation.py`). Tests in
      `tests/test_vegetation.py`. The RET canopy-scattering model of
      P.833 section 3.2 is not implemented.
- [x] 2.11 Polarization mismatch: antenna `polarization` field
      (vertical/horizontal/rhcp/lhcp) and a cross-polarization loss in the
      link (default XPD 20 dB, 3 dB for circular-to-linear). Tests in
      `tests/test_antenna.py` and `tests/test_link.py`.

## Phase 3 - Coverage and gap grid

- [x] 3.1 Azimuth x range x altitude grid for one antenna base
      (`rfgap/coverage.py`, `tools/gap_grid.py`), ground and air targets,
      per band, with antenna patterns and optional clutter. Real KL run:
      (4 altitudes x 72 azimuths x 15 ranges) in 0.6 s, 2.4 % gaps at 2 m
      (12 % towards the east sector), 0 % at 300 m and above.
- [x] 3.2 Gap extraction (`rfgap/gaps.py`): contiguous gap runs per ray
      merged into annular sectors, plus connected-component polygons
      (4-connectivity, azimuth wraps at north, holes kept) used by the API
      and the gap tool's GeoJSON. Tests in `tests/test_gaps.py`.
- [x] 3.3 Acceptance: a synthetic ridge produces a gap behind it that
      shrinks when diffraction is enabled, and a 3 km air target sees over
      it (`tests/test_coverage.py`).
- [ ] 3.4 Gap polygons on a geographic map (the UI shows them in the polar
      plot and can download the GeoJSON; a map overlay is Phase 5.3).

## Phase 4 - HF layer

- [x] 4.1 Ground wave: a Python port of the flat-earth branch of the
      ITU-R P.368-10 reference implementation (LFMF, NTIA/ITS, public
      domain) in `rfgap/hf.py`: surface impedance for both polarizations,
      DeMinco curvature-correction terms, polynomial branch, height gains.
      Wired into `analyse_link(..., groundwave=)` and
      `gap_grid.py --groundwave`. At 7 MHz/30 km: 47 dB excess over land
      vs 1 dB over sea. Tests in `tests/test_hf.py`.
      Ported: the residue-series branch (spherical-earth diffraction) used
      beyond `80 f^(-1/3) km` (41.8 km at 7 MHz), matching NTIA LFMF to
      within 0.05 dB.  Tests in `tests/test_hf.py` (ResidueSeriesTests).
- [x] 4.2a Multi-hop skywave engine (`MultiHopSkywave`): for each hop
      count, take-off angle and path length from the virtual height,
      secant-law MUF, min/max elevation limits (skip zone), one-hop length
      cap, ground reflections and D-layer absorption; foF2 blends day and
      night and grows with sunspot number. Wired into
      `analyse_link(..., skywave=)` and `profile.py --skywave`, with
      `diagnose()` returning hops, angle, MUF and loss. Explicitly **not**
      ITU-R P.533. Tests in `tests/test_hf.py` and `tests/test_link.py`.
- [ ] 4.2b Full skywave engine (ITU-R P.533 or VOACAP-style) with
      ionospheric maps. Source located: the open-source voacapl port
      (github.com/jawatson/voacapl, release v0.7.7) contains the CCIR/URSI
      foF2 maps (`itshfbc/coeffs/fof2CCIR.asc`, `fof2URSI.asc`, monthly
      `coeff01-12.asc`) and the Fortran that evaluates them (REDMAP blends
      the maps by month/SSN, VERSY does the geographic Fourier synthesis,
      VIRTIM the local-time variation, `mufesgan.for` the P.533 field
      strength). Porting is a dedicated effort and the code is not
      vendored here (third-party licence). The VOACAP online service must
      not be scraped - voacap.com explicitly prohibits automated access -
      so the open-source port is the legitimate path.
- [x] 4.2c foF2 map pipeline ported (`rfgap/ionosphere.py`): loads the
      CCIR/URSI monthly coefficient maps, reproduces REDMAP's sunspot
      blending and reads the IKIM series limits. Verified against the real
      voacapl coefficient files. Tests in `tests/test_ionosphere.py`.
- [x] 4.2d Local-time variation ported (VIRTIM): time-harmonic cosine/sine
      series and the 318-coefficient AB assembly from the 2 604-element
      COFION layout (verified offsets IA/IB from voacapw.for). Tests in
      `tests/test_ionosphere.py`.
- [x] 4.2e Geomagnetic field ported: MAGFIN (Jensen-Cain 7x7 spherical
      harmonic model) and MAGVAR's Rawer dip angle plus gyrofrequency
      (`rfgap/ionosphere.py`). Tests in `tests/test_ionosphere.py`.
- [x] 4.2f Reference VOACAP build runs: voacapl v0.7.7 compiled with
      WinLibs gfortran, the coefficient binaries generated from the ASCII
      maps, and `voacapl.exe` produces a full prediction
      (`voacapx.out`, 47 848 bytes for Tangier-Belgrade, June, SSN 100).
      Note: the WinLibs `mingw64/bin` directory must be on PATH or the
      MinGW executables fail silently.
- [x] 4.2g Cross-validated against the reference build (driver in the
      voacapl tree calling REDMAP/MAGVAR/VIRTIM/VERSY and dumping G):
      magnetic dip, gyrofrequency, blended F2COF, the AB vector, the G
      functions and GAMMA(4) all match to float32 precision (G to 6e-7,
      GAMMA(4) = 10.73025 vs 10.73024940). This also found and fixed a real
      bug in the G continuation (`LO == KK` branch), now pinned by a
      regression test.
- [ ] 4.2h Optional: port the remaining P.533 field-strength method
      (`mufesgan.for`) instead of relying on the external reference.
- [x] 4.3a Half-wave dipole pattern with vertical or horizontal
      orientation (azimuth figure-8 for horizontal), tests in
      `tests/test_antenna.py`.
- [x] 4.3b NVIS ground-reflection lobe: with a frequency and a height
      above ground the dipole gets the two-ray factor
      (``sin`` for horizontal, ``cos`` for vertical polarization), so a
      low horizontal dipole peaks overhead and a higher one lowers its
      first lobe. Tests in `tests/test_antenna.py`.
- [x] 4.4a Best-frequency planning (part of 4.4): `muf_mhz`, `fot_mhz`
      (0.85 MUF), `frequency_plan` (2-30 MHz sweep) and `best_frequency`
      on the multi-hop engine. At 1 000 km, day, SSN 100: MUF 25.3 MHz,
      FOT 21.5 MHz, best 25.0 MHz (2.2 dB), 28 MHz unusable, 3.5 MHz at
      48 dB. Tests in `tests/test_hf.py`.
- [ ] 4.4b Acceptance: day/night range difference and a skip zone appear
      in a full P.533 implementation (the prior already shows both
      qualitatively).

## Phase 5 - API and web UI

- [x] 5.1 FastAPI endpoints in the adsim style:
      `GET /api/health`, `GET /api/config`, `POST /api/coverage`,
      `POST /api/profile`, `POST /api/hf_plan`, serving the static UI at `/`
      (`rfgap/api/server.py`, tests in `tests/test_api.py`).
- [x] 5.2 Web UI (`web/`): site presets, band/power/antenna/height inputs,
      clutter, buildings and ground-wave toggles, gap summary table,
      altitude-layered polar coverage plot, sector table, path-profile
      chart with diffracting edges and the loss budget, GeoJSON download.
- [x] 5.3 MapLibre map view (`web/index.html`, `web/app.js`,
      `web/vendor/`): 3-D terrain (CARTO dark + AWS terrarium online, local
      Copernicus DEM tiles offline through `/api/dem`), gap overlay
      filtered by altitude layer, range rings, base and target markers,
      click to move the base, shift-click to set the target, path line.
      Verified in the browser with no console errors.
- [x] 5.4 3-D city render: OSM building footprints with heights
      (`data/osm_buildings_kl.geojson`), served by `/api/buildings` and
      drawn as MapLibre fill-extrusions coloured by height; toggled with
      the same buildings switch as the engine raster. Verified in the
      browser at zoom 14.5 (1 247 footprints, no console errors).
- [x] 5.5 Acceptance: click a site on the map, pick band and target type,
      see the gap overlay for air and ground layers over 3-D terrain.
      (Building extrusions are 5.4.)

## Phase 6 - Validation and report

- [x] 6.1 Calibration mechanism (`rfgap/calibration.py`,
      `tools/calibrate.py`): fits a bias and a dB-per-decade slope to
      measured residuals (`dist_km,loss_db` CSV), saves/loads JSON, and
      applies it via `analyse_link(..., calibration_db=)` or
      `profile.py --calibration`. Tests in `tests/test_calibration.py`.
      Real data: NTIA's legacy VHF/UHF measurements (downloaded archives in
      `data/ntia/`, importer `rfgap/ntia.py`, harness
      `tools/ntia_validate.py`). 6 975 comparisons over 0.5-80.8 km in
      plains, hills and mountains give a median residual of +22.8 dB
      (diffraction-only is optimistic) and a fitted calibration of
      +13.15 dB offset and +5.89 dB/decade slope
      (`data/calibration_ntia.json`). The residual mixes unmodelled
      vegetation, clutter and measurement variability, so this calibrates
      the average, not each mechanism.
- [x] 6.2 Report export: self-contained HTML report per coverage run
      (`rfgap/report.py`, `tools/gap_grid.py --report`): polar SVG per
      altitude layer, gap and sector tables, notes and the gap GeoJSON in
      one file. Tests in `tests/test_report.py`. Excel/PDF export is still
      open if the workbook format is wanted.

## Manmade obstacles and 3D cities

Realistic urban analysis is possible in layers, cheapest first:

1. **DEM as-is.** Copernicus GLO-30 is a surface model (DSM), so buildings
   and tree canopy are already in it at 30 m - coarse, but present.
2. **Building-height raster (implemented).** OSM or Overture building
   footprints with `height`/`levels`, or a national LiDAR DSM where
   available (2-10 m). Rasterise the maximum height per cell and merge it
   into the profile; cells with no height attribute fall back to the DSM or
   the default. This turns "gap behind a hill" into "gap in a street
   canyon" for VHF/UHF ground targets and is cheap enough for the coverage
   grid. `rfgap/surface.py` + `tools/build_osm_heights.py` do this today.
3. **Full 3D city mesh.** CityGML LOD2, OSM 3D extrusions or 3D Tiles for
   the render, and ray tracing for multipath/urban canyon effects. Heavier
   to process and often licence-bound; best kept for the web view and for
   detailed case studies, not the full grid.

What it changes: HF skywave is unaffected by buildings; HF ground wave and
VHF/UHF links are strongly affected in built-up areas, and air targets lose
the effect as altitude increases. A 2 m ground target behind a 30 m
building is a real gap; a 3 000 m air target is not.

## Known limits (prototype)

- Diffraction is the P.526 knife-edge model with Deygout/Bullington
  approximations; no corrected multi-edge model and no rounded obstacles.
- Vegetation loss follows P.833 section 2.1 (woodland attenuation) only;
  the canopy-scattering model, multipath, interference and troposcatter
  are not modelled.  Buildings are an explicit height raster plus P.2108
  statistical clutter, and adding them on top of the Copernicus DSM is an
  upper bound (double count possible).
- Antenna patterns are analytic or gridded gains with polarization
  mismatch included; there is no near-field or mutual coupling.
- HF skywave has a multi-hop prior (not P.533) wired into
  `analyse_link(..., skywave=)` and `profile.py --skywave`.  The full
  P.533 field-strength method is still open; by default HF runs include
  the P.368 ground wave (when enabled) and are labelled skywave-not-assessed.
- The DEM is 30 m planning-grade: not survey truth.
