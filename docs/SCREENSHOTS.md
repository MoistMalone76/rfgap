# Screenshots and demo

Every image here is a real capture of the running app (1600x1000 in headless
Chrome, online basemap). Nothing is mocked up.

## Demo video (13 s)

[Watch the demo (MP4, ~1.1 MB)](demo/rfgap-demo.mp4)

[![demo poster](demo/poster.png)](demo/rfgap-demo.mp4)

It walks through: click the map to place the antenna base -> run a coverage
grid (progress streams in azimuth by azimuth) -> read the gap summary, polar
plot and sector table -> run a path profile -> close it. The cursor and click
rings are drawn over the recording; the app itself is untouched.

Regenerate it after UI changes with `python tools\record_demo.py` (needs the
server running and `imageio` + `imageio-ffmpeg`).

## Gallery

### Main view

![Main view](screenshots/01-main.png)

3-D map, antenna panel, link settings, target and coverage-grid controls.

### Coverage run

![Coverage](screenshots/02-coverage.png)

A run at Kuala Lumpur: gap summary per altitude, polar plot (gap / marginal /
solid / not assessed), sector table, and the reach outline on the map.

### Path profile

![Path profile](screenshots/03-path-profile.png)

Terrain, line of sight, diffracting edges S1... and the full loss budget, with
CSV/PNG export.

### HF frequency plan

![HF plan](screenshots/04-hf-plan.png)

The 2-30 MHz skywave sweep with the MUF line, FOT and the best frequency.

### HF skywave path

![HF skywave](screenshots/06-hf-skywave.png)

An HF profile at 300 km with the skywave path: one hop at 63.4 deg take-off,
virtual height 300 km, MUF 14.53 MHz. The budget shows the skywave excess loss
and marks terrain diffraction as excluded from the total (the ray leaves the
terrain behind).

### Not-assessed cells

![Not assessed](screenshots/05-not-assessed.png)

Hatched cells where no DEM terrain exists (west of Penang), with the N/A
column in the summary - "no data" is never shown as a gap or as coverage.
