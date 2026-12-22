"""Record a short demo of the running UI with a synthetic cursor.

Captures the real page in headless Chrome (start the server first), drives it
with scripted actions and captions, and encodes an MP4 with imageio-ffmpeg:

    python -m pip install imageio imageio-ffmpeg
    python tools\\record_demo.py

Writes docs/demo/rfgap-demo.mp4 and docs/demo/poster.png.  Not part of the
test suite.
"""
import base64
import io
import json
import sys
import tempfile
import time
from pathlib import Path

import imageio.v2 as imageio
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_ui import BROWSER, Browser  # noqa: E402

URL = "http://127.0.0.1:8078/"
OUT = ROOT / "docs" / "demo"
OUT.mkdir(parents=True, exist_ok=True)
W, H, FPS = 1280, 800, 8
frames = []
def load_font(size=18):
    """First available font from a few common platforms, else Pillow's."""
    for path in (r"C:\Windows\Fonts\segoeui.ttf",
                 "/System/Library/Fonts/Helvetica.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


FONT = load_font(18)
CAPTION = {"text": ""}


def capture(browser):
    data = browser.cdp("Page.captureScreenshot", {"format": "png"})["data"]
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


def with_cursor(img, pos, click=0.0):
    out = img.copy()
    dr = ImageDraw.Draw(out, "RGBA")
    x, y = pos
    if click > 0:
        r = 10 + 26 * (1.0 - click)
        dr.ellipse([x - r, y - r, x + r, y + r],
                   outline=(56, 189, 248, int(170 * click)), width=3)
    pts = [(x, y), (x, y + 22), (x + 6, y + 16), (x + 10, y + 24),
           (x + 14, y + 22), (x + 10, y + 14), (x + 17, y + 14)]
    dr.polygon(pts, fill=(255, 255, 255, 240), outline=(20, 20, 20, 255))
    if CAPTION["text"]:
        text = CAPTION["text"]
        width = dr.textlength(text, font=FONT)
        dr.rounded_rectangle([20, H - 60, 60 + width, H - 18], radius=8,
                             fill=(2, 6, 23, 210))
        dr.text((40, H - 52), text, font=FONT, fill=(226, 232, 240, 255))
    return out


def hold(img, n):
    frames.extend([img] * n)


def move(browser, img, start, end, n=7):
    for i in range(1, n + 1):
        t = i / n
        pos = (start[0] + (end[0] - start[0]) * t,
               start[1] + (end[1] - start[1]) * t)
        frames.append(with_cursor(img, pos))
    return end


def click(img, pos, n=4):
    for i in range(n):
        frames.append(with_cursor(img, pos, click=max(1.0 - i / n, 0.25)))


def rect(browser, selector):
    r = browser.eval(
        "(() => { const r = document.querySelector(%s).getBoundingClientRect();"
        " return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()"
        % json.dumps(selector))
    return (r["x"], r["y"])


def wait_status(browser, prefix, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if browser.eval('$("status").textContent').startswith(prefix):
            return True
        time.sleep(0.1)
    return False


browser = Browser(BROWSER, URL)
try:
    browser.cdp("Emulation.setDeviceMetricsOverride",
                {"width": W, "height": H, "deviceScaleFactor": 1,
                 "mobile": False})
    if not browser.wait_for(
            "document.getElementById('band').options.length > 0", timeout=45):
        raise RuntimeError("the UI did not become ready")
    browser.eval("localStorage.clear(); history.replaceState(null, '', '/');"
                 "location.reload(); true")
    if not browser.wait_for(
            "document.getElementById('band').options.length > 0", timeout=45):
        raise RuntimeError("the UI did not reload")
    time.sleep(1.5)

    cur = (640, 520)
    CAPTION["text"] = "Click the map to place the antenna base"
    img = capture(browser)
    hold(with_cursor(img, cur), 3)

    # place the base by clicking the map
    cur = move(browser, img, cur, (640, 380), n=8)
    click(img, cur)
    browser.eval("map.fire('click', { lngLat: { lat: 3.16, lng: 101.70 },"
                 " point: { x: 640, y: 380 }, originalEvent: {} }); true")
    time.sleep(1.0)
    img = capture(browser)
    CAPTION["text"] = "Run coverage for the whole area"
    hold(with_cursor(img, cur), 2)

    # run coverage and capture the progress
    btn = rect(browser, "#run")
    cur = move(browser, img, cur, btn, n=7)
    click(img, cur)
    browser.eval('$("run").click(); true')
    CAPTION["text"] = "Progress streams in, azimuth by azimuth"
    for _ in range(10):
        img = capture(browser)
        frames.append(with_cursor(img, cur))
        time.sleep(0.2)
    wait_status(browser, "coverage done")
    time.sleep(1.2)
    img = capture(browser)
    CAPTION["text"] = "Gap summary, polar plot and sectors per altitude"
    hold(with_cursor(img, cur), 3)

    # run a profile and close the modal
    btn = rect(browser, "#runprofile")
    CAPTION["text"] = "Now one path profile"
    cur = move(browser, img, cur, btn, n=6)
    click(img, cur)
    browser.eval('$("runprofile").click(); true')
    wait_status(browser, "profile done")
    time.sleep(0.6)
    img = capture(browser)
    CAPTION["text"] = "Terrain, line of sight, edges and the loss budget"
    hold(with_cursor(img, cur), 4)
    close = rect(browser, "#profileClose")
    CAPTION["text"] = "Close with the button, Escape or the backdrop"
    cur = move(browser, img, cur, close, n=6)
    click(img, cur)
    browser.eval('$("profileClose").click(); true')
    time.sleep(0.4)
    img = capture(browser)
    hold(with_cursor(img, cur), 2)
finally:
    browser.close()

path = OUT / "rfgap-demo.mp4"
FPS_OUT = 5
debug_dir = Path(tempfile.gettempdir()) / "rfgap-demo-frames"
debug_dir.mkdir(parents=True, exist_ok=True)
for i in (0, 20, 40, 55, len(frames) - 1):
    frames[i].save(debug_dir / f"demo_frame_{i:03d}.png")
frames[-3].save(OUT / "poster.png")
writer = imageio.get_writer(path, fps=FPS_OUT, codec="libx264", quality=8,
                           macro_block_size=None)
for frame in frames:
    writer.append_data(np.asarray(frame))
writer.close()
print(f"wrote {path} ({path.stat().st_size:,} bytes, {len(frames)} frames, "
      f"{len(frames) / FPS_OUT:.1f} s at {FPS_OUT} fps)")
