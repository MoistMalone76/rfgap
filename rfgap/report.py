"""Self-contained HTML/SVG report for a coverage run (no dependencies).

The report embeds one polar SVG per altitude layer (coloured by link
margin), the gap and sector tables, and the gap GeoJSON, so it can be
opened or mailed as one file.
"""
from __future__ import annotations

import html
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from .coverage import CoverageResult
from .gaps import gap_components_to_geojson

_NA = "#3a3f4a"


def _esc(text) -> str:
    return html.escape(str(text))


def margin_color(margin: float, threshold: float) -> str:
    if margin is None or (isinstance(margin, float) and math.isnan(margin)):
        return _NA
    if margin < threshold:
        return "#f5a623"
    if margin < threshold + 10:
        return "#ffd166"
    return "#46c46b"


def coverage_svg(result: CoverageResult, altitude_index: int = 0,
                 size: int = 560) -> str:
    """Polar coverage sketch for one altitude layer, as inline SVG."""
    if not 0 <= altitude_index < len(result.altitudes_m):
        raise ValueError("altitude_index out of range")
    if size < 120:
        raise ValueError("size must be at least 120")
    cx = cy = size / 2.0
    radius = size / 2.0 - 30.0
    max_range = float(result.ranges_km[-1])
    n_az = len(result.azimuths_deg)
    daz = 360.0 / n_az
    dr = (float(result.ranges_km[1] - result.ranges_km[0])
          if len(result.ranges_km) > 1 else float(result.ranges_km[0]))
    layer = result.margin_db[altitude_index]
    threshold = result.gap_threshold_db

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
           f'width="100%" role="img" aria-label="coverage at '
           f'{result.altitudes_m[altitude_index]:.0f} m">',
           f'<rect width="{size}" height="{size}" fill="#0a1424"/>']

    for k in range(1, 6):  # rings every 20 % of the range
        r = radius * k / 5.0
        out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
                   f'fill="none" stroke="#243044" stroke-width="1"/>')
        out.append(f'<text x="{cx + 3:.1f}" y="{cy - r - 2:.1f}" '
                   f'fill="#5f7291" font-size="9" '
                   f'font-family="monospace">{max_range * k / 5.0:.0f} km</text>')
    for label, angle in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
        a = math.radians(angle - 90)
        out.append(f'<line x1="{cx:.1f}" y1="{cy:.1f}" '
                   f'x2="{cx + radius * math.cos(a):.1f}" '
                   f'y2="{cy + radius * math.sin(a):.1f}" '
                   f'stroke="#1b2534" stroke-width="1"/>')
        out.append(f'<text x="{cx + (radius + 12) * math.cos(a) - 4:.1f}" '
                   f'y="{cy + (radius + 12) * math.sin(a) + 4:.1f}" '
                   f'fill="#8fa3bf" font-size="11" '
                   f'font-family="sans-serif">{label}</text>')

    for i, az in enumerate(result.azimuths_deg):
        a0 = math.radians(az - daz / 2.0 - 90.0)
        a1 = math.radians(az + daz / 2.0 - 90.0)
        for j, r in enumerate(result.ranges_km):
            m = layer[i][j]
            if isinstance(m, float) and math.isnan(m):
                continue
            r0 = max(float(r) - dr / 2.0, 0.0) / max_range * radius
            r1 = (float(r) + dr / 2.0) / max_range * radius
            x0, y0 = cx + r1 * math.cos(a0), cy + r1 * math.sin(a0)
            x1, y1 = cx + r1 * math.cos(a1), cy + r1 * math.sin(a1)
            x2, y2 = cx + r0 * math.cos(a1), cy + r0 * math.sin(a1)
            x3, y3 = cx + r0 * math.cos(a0), cy + r0 * math.sin(a0)
            out.append(
                f'<path d="M{x0:.1f} {y0:.1f} A{r1:.1f} {r1:.1f} 0 0 1 '
                f'{x1:.1f} {y1:.1f} L{x2:.1f} {y2:.1f} A{r0:.1f} {r0:.1f} '
                f'0 0 0 {x3:.1f} {y3:.1f} Z" '
                f'fill="{margin_color(m, threshold)}" fill-opacity="0.8"/>')

    out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3" fill="#38bdf8"/>')
    out.append(f'<text x="10" y="18" fill="#e2e8f0" font-size="12" '
               f'font-family="sans-serif">{result.altitudes_m[altitude_index]:.0f} m layer'
               f'</text>')
    out.append("</svg>")
    return "\n".join(out)


def _pct(fraction) -> str:
    if fraction is None or math.isnan(fraction):
        return "-"
    return f"{100 * fraction:.1f} %"


def _gap_table(result: CoverageResult) -> str:
    rows = "".join(
        f"<tr><td>{r['height_m']:.0f} m</td>"
        f"<td>{_pct(r['gap_fraction'])}</td>"
        f"<td>{_pct(r['covered_fraction'])}</td>"
        f"<td>{r['gap_cells']} / {r['assessed_cells']}</td></tr>"
        for r in result.gap_fraction())
    return ("<table><thead><tr><th>Altitude</th><th>Gap</th>"
            "<th>Covered</th><th>Cells</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>")


def _sector_table(result: CoverageResult, altitude_index: int) -> str:
    rows = "".join(
        f"<tr><td>{_esc(s['sector'])}</td>"
        f"<td>{'-' if s['mean_margin_db'] is None else s['mean_margin_db']}</td>"
        f"<td>{'-' if s['min_margin_db'] is None else s['min_margin_db']}</td>"
        f"<td>{'-' if s['gap_fraction'] is None else format(100 * s['gap_fraction'], '.0f') + ' %'}</td></tr>"
        for s in result.sector_summary(altitude_index))
    return ("<table><thead><tr><th>Sector</th><th>Mean margin</th>"
            "<th>Min</th><th>Gap</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>")


def _report_meta(result: CoverageResult, meta: dict | None) -> dict:
    """Default metadata shared by the HTML, Excel and PDF exports."""
    meta = dict(meta or {})
    meta.setdefault("base", f"{result.lat:.4f}, {result.lon:.4f}")
    meta.setdefault("base altitude", f"{result.tx_alt_m:.0f} m")
    meta.setdefault("gap threshold", f"{result.gap_threshold_db:.0f} dB")
    meta.setdefault("azimuths", len(result.azimuths_deg))
    meta.setdefault("ranges", f"{result.ranges_km[0]:.1f}-{result.ranges_km[-1]:.1f} km")
    meta.setdefault("altitudes", ", ".join(f"{h:.0f} m" for h in result.altitudes_m))
    return meta


def coverage_report_html(result: CoverageResult, *,
                         title: str = "rfgap coverage report",
                         meta: dict | None = None) -> str:
    """One self-contained HTML document for a coverage run."""
    meta = _report_meta(result, meta)

    meta_rows = "".join(f"<div class='kv'><span>{_esc(k)}</span>"
                        f"<b>{_esc(v)}</b></div>" for k, v in meta.items())
    svgs = "\n".join(
        f"<h3>{result.altitudes_m[i]:.0f} m</h3>{coverage_svg(result, i)}"
        for i in range(len(result.altitudes_m)))
    notes = "".join(f"<li>{_esc(n)}</li>" for n in result.notes)
    geojson = json.dumps(gap_components_to_geojson(result), indent=1)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
:root {{ color-scheme: dark; }}
body {{ margin: 0; padding: 24px; background: #0b1220; color: #e2e8f0;
        font: 13px/1.5 "Segoe UI", system-ui, sans-serif; }}
h1 {{ font-family: Georgia, serif; font-size: 22px; margin: 0 0 4px; }}
h2 {{ font-family: Georgia, serif; font-size: 17px; margin: 26px 0 8px; }}
h3 {{ font-size: 11px; text-transform: uppercase; letter-spacing: .6px;
      color: #8fa3bf; margin: 14px 0 6px; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
         gap: 16px; align-items: start; }}
.card {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 10px;
         padding: 14px 16px; }}
.kv {{ display: flex; justify-content: space-between; gap: 14px;
       padding: 4px 0; border-bottom: 1px dashed #1e293b; font-size: 12px; }}
.kv span {{ color: #8fa3bf; }}
.kv b {{ font-family: Consolas, monospace; font-weight: 500; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 11px; }}
th {{ text-align: left; color: #8fa3bf; font-weight: 500;
      text-transform: uppercase; font-size: 9px; padding: 4px 3px;
      border-bottom: 1px solid #1e293b; }}
td {{ padding: 4px 3px; border-bottom: 1px solid #172235;
      font-family: Consolas, monospace; }}
td:first-child {{ font-family: "Segoe UI", sans-serif; }}
th:not(:first-child), td:not(:first-child) {{ text-align: right; }}
ul {{ color: #8fa3bf; font-size: 11.5px; padding-left: 18px; }}
details pre {{ max-height: 260px; overflow: auto; font-size: 10px;
               background: #0a1424; border: 1px solid #1e293b;
               border-radius: 8px; padding: 10px; }}
.svg {{ max-width: 560px; }}
</style>
</head>
<body>
<h1>{_esc(title)}</h1>
<div class="card">
  <div class="grid">
    <div>{meta_rows}</div>
    <div>{_gap_table(result)}</div>
  </div>
</div>

<h2>Coverage by altitude layer</h2>
<div class="card"><div class="grid">{svgs}</div>
<p style="color:#8fa3bf;font-size:11px">Green = solid (&ge; 10 dB margin),
amber = marginal, orange = gap below the threshold, grey = not assessed.</p></div>

<h2>Sectors at {result.altitudes_m[0]:.0f} m</h2>
<div class="card">{_sector_table(result, 0)}</div>

<h2>Notes</h2>
<div class="card"><ul>{notes}</ul></div>

<h2>Gap GeoJSON</h2>
<div class="card"><details><summary>show</summary>
<pre>{_esc(geojson)}</pre></details></div>
</body>
</html>
"""


def write_coverage_report(result: CoverageResult, path: str | Path, *,
                          title: str = "rfgap coverage report",
                          meta: dict | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(coverage_report_html(result, title=title, meta=meta),
                    encoding="utf-8")
    return path


# A per-layer matrix above this many cells is summarised instead of written:
# a sheet that is silently truncated would be worse than an honest note.
MAX_EXCEL_CELLS = 500_000


def _cell(value):
    """Spreadsheet value: None (blank) for not assessed / missing."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return None if math.isnan(number) else round(number, 2)


def _percent_cell(fraction):
    return _cell(None if fraction is None else 100.0 * fraction)


def write_coverage_excel(result: CoverageResult, path: str | Path, *,
                         title: str = "rfgap coverage report",
                         meta: dict | None = None) -> Path:
    """Workbook with a summary sheet and one margin matrix per layer.

    Blank matrix cells mean not assessed (no DEM terrain), not a gap.
    """
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise RuntimeError(
            "the Excel export needs openpyxl: python -m pip install openpyxl"
        ) from exc
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = _report_meta(result, meta)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([title])
    ws.append([])
    ws.append(["key", "value"])
    for key, value in meta.items():
        ws.append([str(key), str(value)])
    ws.append([])
    ws.append(["Altitude (m)", "Gap %", "Covered %", "Gap cells",
               "Assessed cells"])
    for row in result.gap_fraction():
        ws.append([_cell(row["height_m"]), _percent_cell(row["gap_fraction"]),
                   _percent_cell(row["covered_fraction"]),
                   row["gap_cells"], row["assessed_cells"]])
    ws.append([])
    ws.append([f"Sectors at {result.altitudes_m[0]:.0f} m",
               "Mean margin (dB)", "Min margin (dB)", "Gap %"])
    for row in result.sector_summary(0):
        ws.append([row["sector"], _cell(row["mean_margin_db"]),
                   _cell(row["min_margin_db"]),
                   _percent_cell(row["gap_fraction"])])
    if result.notes:
        ws.append([])
        ws.append(["Notes"])
        for note in result.notes:
            ws.append([note])

    for index, altitude in enumerate(result.altitudes_m):
        sheet = wb.create_sheet(f"Layer {altitude:.0f} m")
        sheet.append([f"Margin (dB) at {altitude:.0f} m - blank = not "
                      "assessed (no DEM terrain), gap = below "
                      f"{result.gap_threshold_db:.0f} dB"])
        sheet.append([])
        sheet.append(["azimuth \\ range (km)"] +
                     [_cell(r) for r in result.ranges_km])
        cells = len(result.azimuths_deg) * len(result.ranges_km)
        if cells > MAX_EXCEL_CELLS:
            sheet.append([f"grid too large for a full sheet ({cells} cells "
                          f"> {MAX_EXCEL_CELLS}); matrix not written"])
            continue
        for a, azimuth in enumerate(result.azimuths_deg):
            sheet.append([_cell(azimuth)] +
                         [_cell(m) for m in result.margin_db[index][a]])
    wb.save(path)
    return path


_BROWSER_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/microsoft-edge",
)


def find_browser():
    """Path of a Chromium-based browser usable for the PDF export, if any."""
    for candidate in _BROWSER_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    for name in ("chrome", "chromium", "chromium-browser", "google-chrome",
                 "msedge", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def write_coverage_pdf(result: CoverageResult, path: str | Path, *,
                       title: str = "rfgap coverage report",
                       meta: dict | None = None,
                       browser: str | None = None) -> Path:
    """Print the HTML report to PDF with a headless Chromium browser."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    exe = browser or find_browser()
    if not exe or not Path(exe).is_file():
        raise RuntimeError(
            "no Chromium browser (Chrome or Edge) found for the PDF export")
    with tempfile.TemporaryDirectory() as tmp:
        html_path = Path(tmp) / "report.html"
        html_path.write_text(
            coverage_report_html(result, title=title, meta=meta),
            encoding="utf-8")
        proc = subprocess.run(
            [exe, "--headless", "--disable-gpu", "--no-pdf-header-footer",
             f"--print-to-pdf={path.resolve()}", html_path.as_uri()],
            capture_output=True, text=True, timeout=120)
    if not path.is_file() or path.stat().st_size == 0:
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        raise RuntimeError(f"the browser did not write a PDF: {detail}")
    return path
