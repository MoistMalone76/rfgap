"""Browser checks for the web UI: target height units, profile clearing and
error messages.

The test starts the API on a free port and drives a headless Chrome/Edge
through the DevTools protocol.  It is skipped when no browser or the
``websockets`` module is available.
"""
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import httpx

from rfgap.dem import Ground

try:
    from websockets.sync.client import connect as ws_connect
except ImportError:  # pragma: no cover - optional test dependency
    ws_connect = None

ROOT = Path(__file__).resolve().parents[1]
HAS_DEM = Ground().has_cover(3.139, 101.687)

BROWSER_CANDIDATES = [
    os.environ.get("RFGAP_CHROME"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]

# Wait until the page has its config and the map has drawn the HF rays
# (5 landing markers), which means the map sources are wired.
READY_JS = """
(() => {
  const b = document.getElementById("band");
  if (!b || !b.options.length) return false;
  if (document.querySelectorAll(".hf-label").length !== 5) {
    b.value = "hf";
    b.dispatchEvent(new Event("change", {bubbles: true}));
  }
  return document.querySelectorAll(".hf-label").length === 5;
})()
"""

WAIT_STATUS_JS = """
const waitStatus = async (el) => {
  const t0 = Date.now();
  while (Date.now() - t0 < 20000) {
    const s = el.textContent;
    if (s.startsWith("profile done") || s.startsWith("profile failed")) return s;
    await new Promise(r => setTimeout(r, 100));
  }
  return el.textContent;
};
"""


def find_browser():
    for path in BROWSER_CANDIDATES:
        if path and Path(path).is_file():
            return path
    return None


def start_server():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "rfgap.api.server:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}/"
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("server exited early")
        try:
            if httpx.get(base + "api/health", timeout=0.5).status_code == 200:
                return proc, base
        except httpx.HTTPError:
            pass
        time.sleep(0.15)
    proc.kill()
    raise RuntimeError("server did not start")


class Browser:
    """Headless Chrome/Edge launched on a temp profile, with one page."""

    def __init__(self, exe, url):
        self.tmp = tempfile.mkdtemp(prefix="rfgap-ui-")
        self.proc = None
        self.ws = None
        self._cm = None
        self.next_id = 0
        self.proc = subprocess.Popen(
            [exe, "--headless=new", "--no-first-run",
             "--no-default-browser-check", "--disable-extensions",
             "--disable-background-networking", "--disable-sync",
             "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
             "--ignore-gpu-blocklist",
             f"--user-data-dir={self.tmp}",
             "--remote-debugging-port=0",
             "--window-size=1400,900", url],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port = self._read_port()
        ws_url = self._page_ws(port)
        self._cm = ws_connect(ws_url, max_size=None, open_timeout=10)
        self.ws = self._cm.__enter__()

    def _read_port(self):
        port_file = Path(self.tmp) / "DevToolsActivePort"
        deadline = time.time() + 20
        while time.time() < deadline:
            if port_file.is_file():
                lines = port_file.read_text().splitlines()
                if lines:
                    return int(lines[0])
            if self.proc.poll() is not None:
                break
            time.sleep(0.1)
        raise RuntimeError("browser did not open a DevTools port")

    def _page_ws(self, port):
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                pages = httpx.get(f"http://127.0.0.1:{port}/json/list",
                                  timeout=1.0).json()
                for page in pages:
                    if page.get("type") == "page" and page.get("webSocketDebuggerUrl"):
                        return page["webSocketDebuggerUrl"]
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError("browser page not found")

    def eval(self, expression, timeout=30.0):
        self.next_id += 1
        msg_id = self.next_id
        self.ws.send(json.dumps({
            "id": msg_id, "method": "Runtime.evaluate",
            "params": {"expression": expression, "awaitPromise": True,
                       "returnByValue": True},
        }))
        deadline = time.time() + timeout
        while True:
            remaining = max(0.1, deadline - time.time())
            msg = json.loads(self.ws.recv(timeout=remaining))
            if msg.get("id") != msg_id:
                continue
            result = msg.get("result", {})
            if "exceptionDetails" in result:
                raise AssertionError(
                    "JS error: " + json.dumps(result["exceptionDetails"])[:500])
            return result.get("result", {}).get("value")

    def wait_for(self, expression, timeout=30.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.eval(expression, timeout=max(1.0, deadline - time.time())):
                    return True
            except Exception:
                pass
            time.sleep(0.15)
        return False

    def cdp(self, method, params=None):
        """Raw DevTools command (e.g. viewport emulation for CSS checks)."""
        self.next_id += 1
        msg_id = self.next_id
        self.ws.send(json.dumps({"id": msg_id, "method": method,
                                 "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") != msg_id:
                continue
            if "error" in msg:
                raise AssertionError(f"CDP {method} failed: {msg['error']}")
            return msg.get("result", {})

    def close(self):
        if self._cm is not None:
            with contextlib.suppress(Exception):
                self._cm.__exit__(None, None, None)
            self._cm = None
            self.ws = None
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=5)
            if self.proc.poll() is None:
                self.proc.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)


BROWSER = find_browser()


@unittest.skipUnless(BROWSER, "no Chrome/Edge found; set RFGAP_CHROME to the browser path")
@unittest.skipUnless(ws_connect,
                     "websockets is missing; run: python -m pip install -r requirements.txt")
class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = None
        cls.browser = None
        try:
            cls.server, cls.url = start_server()
            cls.browser = Browser(BROWSER, cls.url)
            if not cls.browser.wait_for(READY_JS, timeout=45):
                status = cls.browser.eval(
                    "document.getElementById('status') ? "
                    "document.getElementById('status').textContent : 'no page'")
                raise AssertionError(f"UI did not become ready: {status}")
        except RuntimeError as e:
            cls.tearDownClass()
            raise unittest.SkipTest(f"cannot start UI check: {e}")
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "browser", None) is not None:
            cls.browser.close()
            cls.browser = None
        if getattr(cls, "server", None) is not None:
            cls.server.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                cls.server.wait(timeout=5)
            if cls.server.poll() is None:
                cls.server.kill()
            cls.server = None

    def setUp(self):
        # the UI persists its last scenario in localStorage and the URL hash;
        # tests start from a clean slate (the persistence tests set it again)
        self.browser.eval("localStorage.removeItem('rfgap_scenario_v1'); "
                          "history.replaceState(null, '', location.pathname); "
                          "location.reload(); true")
        self.assertTrue(self.browser.wait_for(READY_JS, timeout=45),
                        "page did not reload")

    def test_feet_field_syncs_with_metres(self):
        res = self.browser.eval("""(() => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          const label = () => {
            const el = document.querySelector(".target-pin .lbl");
            return el ? el.textContent : null;
          };
          type("tbearing", 45);
          type("trange", 10);
          type("thft", 10000);
          const ft = { th: $("th").value, thft: $("thft").value,
                       hint: $("thHint").textContent, label: label() };
          type("thft", "");
          const cleared = { th: $("th").value, thft: $("thft").value };
          type("th", 5000);
          const m = { th: $("th").value, thft: $("thft").value,
                      hint: $("thHint").textContent };
          return { ft, cleared, m };
        })()""")
        self.assertEqual(res["ft"]["th"], "3048")
        self.assertEqual(res["ft"]["hint"], "3048 m = 10000 ft")
        self.assertEqual(res["ft"]["label"], "TARGET 3048 m (10000 ft)")
        self.assertEqual(res["cleared"]["th"], "3048")
        self.assertEqual(res["m"]["thft"], "16404.2")
        self.assertEqual(res["m"]["hint"], "5000 m = 16404 ft")

    def test_error_messages_name_field_and_value(self):
        res = self.browser.eval("""(async () => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          """ + WAIT_STATUS_JS + """
          const out = {};
          type("lat", 40);
          type("lon", 40);
          $("runprofile").click();
          out.dem = await waitStatus($("status"));
          out.budgetEmpty = $("budget").innerHTML === "";
          try {
            await postJSON("/api/profile",
              {...linkBody(), lat1: 95, lon1: 101.687, target_height_m: 2});
            out.validation = "no error";
          } catch (e) {
            out.validation = e.message;
          }
          return out;
        })()""")
        self.assertIn("profile failed: no DEM tile", res["dem"])
        self.assertIn("base latitude 40.0000 deg", res["dem"])
        self.assertIn("base longitude 40.0000 deg", res["dem"])
        self.assertTrue(res["budgetEmpty"])
        self.assertIn("target latitude (lat1) = 95", res["validation"])
        self.assertIn("less than or equal to 90", res["validation"])

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_short_path_error_names_target(self):
        res = self.browser.eval("""(async () => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          """ + WAIT_STATUS_JS + """
          type("tbearing", 45);
          type("trange", 0);
          $("runprofile").click();
          return { status: await waitStatus($("status")),
                   budgetEmpty: $("budget").innerHTML === "" };
        })()""")
        self.assertIn("profile failed: path is too short (0.000 km)",
                      res["status"])
        self.assertIn("base latitude 3.1390 deg", res["status"])
        self.assertIn("target latitude 3.1390 deg", res["status"])
        self.assertIn("target longitude 101.6870 deg", res["status"])
        self.assertTrue(res["budgetEmpty"])

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile_clears_when_band_changes(self):
        res = self.browser.eval("""(async () => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          const setBand = (v) => {
            const b = $("band");
            b.value = v;
            b.dispatchEvent(new Event("change", {bubbles: true}));
          };
          """ + WAIT_STATUS_JS + """
          const labels = () =>
            [...document.querySelectorAll(".hf-label")].map(e => e.textContent);
          const canvasBlank = () => {
            const c = $("profile");
            const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
            for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return false;
            return true;
          };
          setBand("hf");
          $("skywave").checked = true;
          type("tbearing", 0);
          type("trange", 250);
          $("runprofile").click();
          const done = await waitStatus($("status"));
          const hf = { status: done,
                       budgetFilled: $("budget").innerHTML.length > 0,
                       hopMuf: labels().filter(t => t.includes("MUF")),
                       canvasBlank: canvasBlank() };
          setBand("uhf");
          const uhf = { freq: $("freq").value,
                        budgetEmpty: $("budget").innerHTML === "",
                        labels: labels(),
                        canvasBlank: canvasBlank() };
          // a failed HF profile keeps the 5 HF ray landing labels
          setBand("hf");
          type("trange", 0);
          $("runprofile").click();
          const failed = await waitStatus($("status"));
          const afterFail = { status: failed,
                              budgetEmpty: $("budget").innerHTML === "",
                              labels: labels() };
          return { hf, uhf, afterFail };
        })()""")
        self.assertTrue(res["hf"]["status"].startswith("profile done"))
        self.assertTrue(res["hf"]["budgetFilled"])
        self.assertEqual(len(res["hf"]["hopMuf"]), 1)
        self.assertFalse(res["hf"]["canvasBlank"])
        self.assertEqual(res["uhf"]["freq"], "300")
        self.assertTrue(res["uhf"]["budgetEmpty"])
        self.assertEqual(res["uhf"]["labels"], [])
        self.assertTrue(res["uhf"]["canvasBlank"])
        self.assertIn("profile failed: path is too short", res["afterFail"]["status"])
        self.assertTrue(res["afterFail"]["budgetEmpty"])
        self.assertEqual(len(res["afterFail"]["labels"]), 5)

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile_clears_when_profile_inputs_change(self):
        res = self.browser.eval("""(async () => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          const change = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("change", {bubbles: true}));
          };
          const tick = (id, on) => {
            $(id).checked = on;
            $(id).dispatchEvent(new Event("change", {bubbles: true}));
          };
          const labels = () =>
            [...document.querySelectorAll(".hf-label")].map(e => e.textContent);
          const canvasBlank = () => {
            const c = $("profile");
            const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
            for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return false;
            return true;
          };
          """ + WAIT_STATUS_JS + """
          change("band", "hf");
          type("tbearing", 0);
          type("trange", 250);
          $("skywave").checked = true;
          const cases = [
            ["target bearing", () => type("tbearing", 10)],
            ["target range", () => type("trange", 200)],
            ["target height m", () => type("th", 10)],
            ["target height ft", () => type("thft", 100)],
            ["base latitude", () => type("lat", 3.14)],
            ["antenna height", () => type("txh", 16)],
            ["transmit gain", () => type("txg", 3)],
            ["receive gain", () => type("rxg", 3)],
            ["antenna", () => change("antenna", "monopole")],
            ["panel azimuth", () => type("panelaz", 120)],
            ["clutter", () => type("clutter", 10)],
            ["buildings", () => tick("buildings", false)],
            ["groundwave", () => tick("groundwave", true)],
            ["skywave", () => tick("skywave", false)],
            ["UTC hour", () => type("skyhour", 6)],
            ["month", () => type("skymonth", 3)],
            ["sunspots", () => type("skyssn", 200)],
          ];
          const failures = [];
          for (const [name, apply] of cases) {
            $("runprofile").click();
            const status = await waitStatus($("status"));
            const before = {
              done: status.startsWith("profile done"),
              budget: $("budget").innerHTML.length > 0,
              muf: labels().some(t => t.includes("MUF")),
              drawn: !canvasBlank(),
            };
            apply();
            const cleared = $("budget").innerHTML === "" && canvasBlank();
            const current = labels();
            const generic = current.length === 5 &&
              new Set(current).size === 5 &&
              current.every(t => /^[0-9]+\u00b0 \u00b7 [0-9]+ km$/.test(t));
            if (!(before.done && before.budget && before.muf && before.drawn &&
                  cleared && generic)) {
              failures.push({ name, before, cleared, labels: current });
            }
            if (name === "skywave") $("skywave").checked = true;
            if (name === "groundwave") $("groundwave").checked = false;
          }
          // after all the clearing, a new skywave profile labels itself again
          $("runprofile").click();
          const again = await waitStatus($("status"));
          const finalLabels = labels();
          return { failures,
                   again,
                   finalMuf: finalLabels.filter(t => t.includes("MUF")).length };
        })()""")
        self.assertEqual(res["failures"], [])
        self.assertTrue(res["again"].startswith("profile done"), res["again"])
        self.assertEqual(res["finalMuf"], 1)

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_change_during_profile_discards_stale_result(self):
        res = self.browser.eval("""(async () => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          const change = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("change", {bubbles: true}));
          };
          const labels = () =>
            [...document.querySelectorAll(".hf-label")].map(e => e.textContent);
          const canvasBlank = () => {
            const c = $("profile");
            const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
            for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return false;
            return true;
          };
          change("band", "hf");
          type("tbearing", 0);
          type("trange", 250);
          $("skywave").checked = true;
          $("runprofile").click();
          // change an input while the request is still in flight
          type("trange", 200);
          const t0 = Date.now();
          while (Date.now() - t0 < 20000 &&
                 $("status").textContent.startsWith("running profile")) {
            await new Promise(r => setTimeout(r, 50));
          }
          const current = labels();
          return {
            status: $("status").textContent,
            budgetEmpty: $("budget").innerHTML === "",
            canvasBlank: canvasBlank(),
            generic: current.length === 5 &&
              new Set(current).size === 5 &&
              current.every(t => /^[0-9]+\u00b0 \u00b7 [0-9]+ km$/.test(t)),
          };
        })()""")
        self.assertEqual(res["status"], "profile input changed - run profile again")
        self.assertTrue(res["budgetEmpty"])
        self.assertTrue(res["canvasBlank"])
        self.assertTrue(res["generic"])

    def test_dragged_markers_update_the_inputs(self):
        res = self.browser.eval("""(() => {
          baseMarker.setLngLat([101.7, 3.2]);
          onBaseDragged();
          const base = { lat: $("lat").value, lon: $("lon").value };
          targetMarker.setLngLat([101.8, 3.3]);
          onTargetDragged();
          const target = { tlat: $("tlat").value, tlon: $("tlon").value,
                           bearing: +$("tbearing").value,
                           bearingRaw: $("tbearing").value,
                           range: +$("trange").value };
          return { base, target };
        })()""")
        self.assertEqual(res["base"], {"lat": "3.2000", "lon": "101.7000"})
        self.assertAlmostEqual(res["target"]["bearing"], 45.0, delta=1.0)
        # one decimal at most, not 292.7486290992491
        self.assertEqual(len(res["target"]["bearingRaw"].split(".")[1]), 1)
        self.assertAlmostEqual(res["target"]["range"], 15.7, delta=0.2)
        # the marker position round-trips through bearing/range (1 decimal)
        self.assertAlmostEqual(float(res["target"]["tlat"]), 3.3, delta=0.001)
        self.assertAlmostEqual(float(res["target"]["tlon"]), 101.8, delta=0.001)

    def test_profile_modal_closes_with_escape_and_backdrop(self):
        res = self.browser.eval("""(() => {
          const pm = $("profileModal");
          pm.hidden = false;
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
          const afterEscape = pm.hidden;
          pm.hidden = false;
          pm.click();
          const afterBackdrop = pm.hidden;
          pm.hidden = false;
          document.querySelector(".profile-modal-card").click();
          const afterCard = pm.hidden;
          return { afterEscape, afterBackdrop, afterCard };
        })()""")
        self.assertTrue(res["afterEscape"])
        self.assertTrue(res["afterBackdrop"])
        self.assertFalse(res["afterCard"])

    def test_profile_modal_is_a_dialog_with_a_focus_trap(self):
        res = self.browser.eval("""(() => {
          const pm = $("profileModal");
          const card = pm.querySelector(".profile-modal-card");
          $("runprofile").focus();
          openProfileModal();
          const opened = !pm.hidden;
          const role = pm.getAttribute("role");
          const modal = pm.getAttribute("aria-modal");
          const labelled = pm.getAttribute("aria-labelledby") === "profileTitle";
          const cardFocused = document.activeElement === card;
          const items = [...pm.querySelectorAll(
            'a[href], button:not([disabled]), input:not([disabled]), ' +
            'select:not([disabled]), textarea:not([disabled]), ' +
            '[tabindex]:not([tabindex="-1"])')]
            .filter((el) => el.getClientRects().length > 0);
          const first = items[0];
          const last = items[items.length - 1];
          last.focus();
          last.dispatchEvent(new KeyboardEvent("keydown",
            { key: "Tab", bubbles: true, cancelable: true }));
          const wrapsForward = document.activeElement === first;
          first.focus();
          first.dispatchEvent(new KeyboardEvent("keydown",
            { key: "Tab", shiftKey: true, bubbles: true, cancelable: true }));
          const wrapsBack = document.activeElement === last;
          card.focus();
          card.dispatchEvent(new KeyboardEvent("keydown",
            { key: "Tab", shiftKey: true, bubbles: true, cancelable: true }));
          const cardWrapsBack = document.activeElement === last;
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
          return { opened, role, modal, labelled, cardFocused,
                   wrapsForward, wrapsBack, cardWrapsBack,
                   closed: pm.hidden,
                   restored: document.activeElement === $("runprofile") };
        })()""")
        self.assertTrue(res["opened"])
        self.assertEqual(res["role"], "dialog")
        self.assertEqual(res["modal"], "true")
        self.assertTrue(res["labelled"])
        self.assertTrue(res["cardFocused"])
        self.assertTrue(res["wrapsForward"])
        self.assertTrue(res["wrapsBack"])
        self.assertTrue(res["cardWrapsBack"])
        self.assertTrue(res["closed"])
        self.assertTrue(res["restored"])

    def test_form_state_survives_reload(self):
        self.browser.eval("""(() => {
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          };
          type("power", 42);
          type("txh", 17);
          type("threshold", 5);
          $("antenna").value = "monopole";
          $("antenna").dispatchEvent(new Event("change", { bubbles: true }));
          location.reload();
          return true;
        })()""")
        self.assertTrue(self.browser.wait_for(
            'document.getElementById("power").value === "42"', timeout=30))
        res = self.browser.eval("""({
          power: $("power").value, txh: $("txh").value,
          threshold: $("threshold").value, antenna: $("antenna").value,
        })""")
        self.assertEqual(res, {"power": "42", "txh": "17",
                               "threshold": "5", "antenna": "monopole"})

    def test_inline_field_error_under_the_input(self):
        res = self.browser.eval("""(async () => {
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          };
          type("lat", 95);
          $("run").click();
          const t0 = Date.now();
          while (Date.now() - t0 < 10000 &&
                 !document.querySelector(".field-error")) {
            await new Promise(r => setTimeout(r, 50));
          }
          const msg = document.querySelector(".field-error");
          return { text: msg ? msg.textContent : null,
                   invalid: $("lat").classList.contains("invalid"),
                   status: $("status").textContent,
                   title: $("status").title };
        })()""")
        self.assertIsNotNone(res["text"])
        self.assertIn("less than or equal to 90", res["text"])
        self.assertIn("95", res["text"])
        self.assertTrue(res["invalid"])
        self.assertIn("coverage failed", res["status"])
        self.assertEqual(res["title"], res["status"])

    def test_cancel_stops_a_running_coverage(self):
        res = self.browser.eval("""(async () => {
          $("run").click();
          $("cancel").click();
          const t0 = Date.now();
          while (Date.now() - t0 < 5000 &&
                 $("status").textContent !== "coverage cancelled") {
            await new Promise(r => setTimeout(r, 50));
          }
          return { status: $("status").textContent,
                   cancelHidden: $("cancel").hidden,
                   runEnabled: !$("run").disabled };
        })()""")
        self.assertEqual(res["status"], "coverage cancelled")
        self.assertTrue(res["cancelHidden"])
        self.assertTrue(res["runEnabled"])

    def test_coverage_cells_carry_tooltip_properties(self):
        props = self.browser.eval("""(() => coverageCells({
          base: { lat: 3.0, lon: 101.0 },
          azimuths_deg: [0, 90], ranges_km: [1, 2],
          altitudes_m: [2], margin_db: [[[1, null], [3, 4]]],
          gap_threshold_db: 0,
        }, 0).features.map((f) => f.properties))()""")
        self.assertEqual(len(props), 4)
        self.assertEqual(props[0], {"margin": 1, "assessed": True,
                                    "altitude_m": 2,
                                    "azimuth_deg": 0, "range_km": 1})
        self.assertFalse(props[1]["assessed"])
        self.assertIsNone(props[1]["margin"])
        self.assertEqual(props[3]["azimuth_deg"], 90)
        self.assertEqual(props[3]["range_km"], 2)

    def test_unassessed_cell_popup_says_so(self):
        text = self.browser.eval("""(() => {
          showCellPopup({ margin: null, assessed: false, altitude_m: 2,
                          azimuth_deg: 90, range_km: 3 }, { lat: 3, lng: 101 });
          const tip = document.querySelector(".cell-tip");
          return tip ? tip.textContent : null;
        })()""")
        self.assertIn("not assessed", text)
        self.assertIn("no DEM", text)
        self.assertIn("az 90", text)

    def test_summary_shows_not_assessed_cells(self):
        cells = self.browser.eval("""(() => {
          state.coverage = {
            base: { lat: 3.0, lon: 101.0, alt_m: 10 },
            azimuths_deg: [0, 90, 180, 270], ranges_km: [1, 2],
            gap_fraction: [{ height_m: 2, gap_fraction: 0.25,
                             covered_fraction: 0.75, gap_cells: 2,
                             assessed_cells: 6 }],
            notes: [],
          };
          renderSummary();
          return [...document.querySelectorAll("#summary tbody td")]
            .map((td) => td.textContent.trim());
        })()""")
        self.assertEqual(cells, ["2 m", "25.0%", "75.0%", "2", "2 / 6"])
        self.assertIn("no DEM terrain",
                      self.browser.eval('$("summary").textContent'))

    def test_view_control_goes_to_base(self):
        res = self.browser.eval("""(async () => {
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          };
          type("lat", 3.2);
          type("lon", 101.7);
          const btn = document.querySelector(
            'button[title="Go to the antenna base"]');
          if (!btn) return { found: false };
          btn.click();
          const t0 = Date.now();
          while (Date.now() - t0 < 4000) {
            const c = map.getCenter();
            if (Math.abs(c.lat - 3.2) < 0.01 && Math.abs(c.lng - 101.7) < 0.01) {
              return { found: true, lat: c.lat, lng: c.lng };
            }
            await new Promise(r => setTimeout(r, 100));
          }
          const c = map.getCenter();
          return { found: true, timeout: true, lat: c.lat, lng: c.lng };
        })()""")
        self.assertTrue(res["found"])
        self.assertNotIn("timeout", res)
        self.assertAlmostEqual(res["lat"], 3.2, delta=0.01)
        self.assertAlmostEqual(res["lng"], 101.7, delta=0.01)

    def test_hash_link_restores_a_scenario(self):
        self.browser.eval("""(() => {
          const data = { power: "33", threshold: "7", antenna: "monopole" };
          history.replaceState(null, "",
            "#" + encodeURIComponent(JSON.stringify(data)));
          location.reload();
          return true;
        })()""")
        self.assertTrue(self.browser.wait_for(
            'document.getElementById("power").value === "33"', timeout=30))
        res = self.browser.eval("""({ power: $("power").value,
          threshold: $("threshold").value, antenna: $("antenna").value })""")
        self.assertEqual(res, {"power": "33", "threshold": "7",
                               "antenna": "monopole"})

    def test_profile_csv_export(self):
        text = self.browser.eval("""(() => profileCsv({ points: [
          { dist_km: 0, lat: 3.0, lon: 101.0,
            terrain_m: 50, surface_m: 50, los_m: 65 },
          { dist_km: 1.2, lat: 3.01, lon: 101.01,
            terrain_m: 60, surface_m: 72, los_m: 64.5 },
        ] }))()""")
        lines = text.strip().splitlines()
        self.assertEqual(lines[0], "dist_km,lat,lon,terrain_m,surface_m,los_m")
        self.assertEqual(lines[1], "0,3,101,50,50,65")
        self.assertEqual(lines[2], "1.2,3.01,101.01,60,72,64.5")

    def test_panel_toggle_collapses_the_panel(self):
        res = self.browser.eval("""(() => {
          const btn = $("panelToggle");
          btn.click();
          const collapsed = $("panel").classList.contains("collapsed");
          const label = btn.textContent;
          btn.click();
          return { collapsed, label,
                   expanded: !$("panel").classList.contains("collapsed") };
        })()""")
        self.assertTrue(res["collapsed"])
        self.assertEqual(res["label"], "Show panel")
        self.assertTrue(res["expanded"])

    def test_keyboard_shortcut_starts_and_cancels_coverage(self):
        res = self.browser.eval("""(async () => {
          document.dispatchEvent(new KeyboardEvent("keydown",
            { key: "Enter", ctrlKey: true, bubbles: true }));
          const started = !$("cancel").hidden;
          $("cancel").click();
          const t0 = Date.now();
          while (Date.now() - t0 < 5000 &&
                 $("status").textContent !== "coverage cancelled") {
            await new Promise(r => setTimeout(r, 50));
          }
          return { started, status: $("status").textContent };
        })()""")
        self.assertTrue(res["started"])
        self.assertEqual(res["status"], "coverage cancelled")

    def test_hf_plan_draws_the_sweep_chart(self):
        res = self.browser.eval("""(async () => {
          const el = $("trange");
          el.value = "300";
          el.dispatchEvent(new Event("input", { bubbles: true }));
          $("hfplan").click();
          const t0 = Date.now();
          while (Date.now() - t0 < 10000 &&
                 !document.querySelector("#hfplanChart svg")) {
            await new Promise(r => setTimeout(r, 100));
          }
          const svg = document.querySelector("#hfplanChart svg");
          return { hasSvg: !!svg,
                   points: svg ? svg.querySelector("polyline").getAttribute("points") : null,
                   muf: svg ? !!svg.querySelector(".muf") : false };
        })()""")
        self.assertTrue(res["hasSvg"])
        self.assertTrue(res["points"])
        self.assertTrue(res["muf"])

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_coverage_streams_draws_polar_and_animates_layers(self):
        res = self.browser.eval("""(async () => {
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          };
          const canvas = $("polar");
          const painted = () => {
            const px = canvas.getContext("2d")
              .getImageData(0, 0, canvas.width, canvas.height).data;
            let n = 0;
            for (let i = 3; i < px.length; i += 4) if (px[i] !== 0) n++;
            return n;
          };
          const placeholder = painted();
          const band = $("band");
          band.value = "vhf";
          band.dispatchEvent(new Event("change", { bubbles: true }));
          type("maxrange", 2);
          type("azstep", 45);
          type("rstep", 1);
          type("alts", "2,300");
          $("run").click();
          const t0 = Date.now();
          while (Date.now() - t0 < 30000 &&
                 !$("status").textContent.startsWith("coverage done")) {
            await new Promise(r => setTimeout(r, 50));
          }
          const done = $("status").textContent;
          const progressHidden = $("progress").hidden;
          const covered = painted();
          const patternImages = ["band-gap", "band-marginal", "band-solid", "band-na"]
            .every(id => map.hasImage(id));
          const patternExpr = Array.isArray(
            map.getPaintProperty("coverage-fill", "fill-pattern"));
          const t1 = Date.now();
          while (Date.now() - t1 < 4000 && map.isMoving()) {
            await new Promise(r => setTimeout(r, 100));
          }
          const zoom = map.getZoom();
          let visible = false;
          const t2 = Date.now();
          while (Date.now() - t2 < 4000 && !visible) {
            const r = $("summary").getBoundingClientRect();
            visible = r.top >= 0 && r.top < window.innerHeight;
            if (!visible) await new Promise(r => setTimeout(r, 100));
          }
          $("layerPlay").click();
          await new Promise(r => setTimeout(r, 1400));
          const played = $("layer").value;
          $("layerPlay").click();
          await new Promise(r => setTimeout(r, 1200));
          const stopped = $("layer").value;
          type("power", 31);
          const stale = $("resultBlock").classList.contains("stale");
          const staleTag = $("gridTag").textContent;
          return { done, progressHidden, placeholder, covered, patternImages,
                   patternExpr, zoom, visible, played, stopped, stale, staleTag };
        })()""")
        self.assertTrue(res["done"].startswith("coverage done"), res["done"])
        self.assertTrue(res["progressHidden"])
        self.assertGreater(res["placeholder"], 0)   # empty-state message
        self.assertGreater(res["covered"], 1000)     # real polar plot
        self.assertTrue(res["patternImages"])        # band textures registered
        self.assertTrue(res["patternExpr"])          # map textured, not colour-only
        self.assertGreater(res["zoom"], 11)          # fitted to the extent
        self.assertTrue(res["visible"])              # scrolled into view
        self.assertEqual(res["played"], "1")
        self.assertEqual(res["stopped"], "1")
        self.assertTrue(res["stale"])
        self.assertEqual(res["staleTag"], "stale")

    def test_inspect_mode_pins_cell_details(self):
        res = self.browser.eval("""(() => {
          const band = $("band");
          band.value = "vhf";
          band.dispatchEvent(new Event("change", { bubbles: true }));
          const radio = document.querySelector(
            'input[name="clickmode"][value="inspect"]');
          radio.checked = true;
          radio.dispatchEvent(new Event("change", { bubbles: true }));
          const before = { lat: $("lat").value, lon: $("lon").value };
          const orig = map.queryRenderedFeatures;
          map.queryRenderedFeatures = () => [{
            properties: { margin: 12.3, altitude_m: 2, azimuth_deg: 90,
                          range_km: 3 },
          }];
          const hit = inspectCoverageAt({ x: 10, y: 10 },
                                        { lat: 3.0, lng: 101.0 });
          const tip = document.querySelector(".cell-tip");
          const txt = tip ? tip.textContent : null;
          map.queryRenderedFeatures = () => [];
          map.fire("click", { lngLat: { lat: 3.5, lng: 101.5 },
                              point: { x: 20, y: 20 }, originalEvent: {} });
          const after = { lat: $("lat").value, lon: $("lon").value };
          map.queryRenderedFeatures = orig;
          return { mode: clickMode, before, after, txt,
                   margin: hit ? hit.margin : null };
        })()""")
        self.assertEqual(res["mode"], "inspect")
        # a click in inspect mode must not move the antenna base
        self.assertEqual(res["before"], res["after"])
        self.assertIn("12.3 dB", res["txt"])
        self.assertIn("az 90", res["txt"])
        self.assertEqual(res["margin"], 12.3)

    def test_budget_edge_list(self):
        text = self.browser.eval("""(() => {
          renderBudget({
            budget: { status: "solid", fspl_db: 1.0, diffraction_db: 9.9,
                      diffraction_in_total: true, clutter_db: 0.0,
                      bel_db: 0.0, groundwave_db: 0.0, skywave_db: null,
                      total_db: 10.9, margin_db: 4.0, tx_gain_dbi: 2.0,
                      rx_gain_dbi: 2.0 },
            edges: [{ index: 2, v: 1.0, loss_db: 9.9 }],
            points: [{ dist_km: 0 }, { dist_km: 1 }, { dist_km: 2 }],
            notes: [],
          });
          return $("edgeList").textContent;
        })()""")
        self.assertIn("S1 at 2 km", text)
        self.assertIn("9.9 dB", text)

    def test_small_type_and_contrast(self):
        res = self.browser.eval("""(() => {
          const lum = (css) => {
            const [r, g, b] = css.match(/[0-9.]+/g).slice(0, 3)
              .map(Number).map((v) => {
                v /= 255;
                return v <= 0.03928 ? v / 12.92
                  : Math.pow((v + 0.055) / 1.055, 2.4);
              });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b;
          };
          const ratio = (a, b) => {
            const l1 = lum(a), l2 = lum(b);
            return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
          };
          const muted = getComputedStyle(document.querySelector(".muted")).color;
          return {
            label: parseFloat(
              getComputedStyle(document.querySelector(".field label")).fontSize),
            caption: parseFloat(
              getComputedStyle(document.querySelector(".caption")).fontSize),
            contrast: ratio(muted, "rgb(11, 18, 32)"),
          };
        })()""")
        self.assertGreaterEqual(res["label"], 10.5)
        self.assertGreaterEqual(res["caption"], 11.0)
        self.assertGreaterEqual(res["contrast"], 4.5)

    def test_margin_csv_export(self):
        text = self.browser.eval("""(() => marginCsv({
          azimuths_deg: [0, 90], ranges_km: [1, 2], altitudes_m: [2],
          margin_db: [[[1.5, null], [2.25, 3]]],
        }, 0))()""")
        lines = text.strip().splitlines()
        self.assertEqual(lines[0], "azimuth_deg,range_km,altitude_m,margin_db")
        self.assertEqual(lines[1], "0,1,2,1.5")
        self.assertEqual(lines[2], "0,2,2,")
        self.assertEqual(lines[3], "90,1,2,2.25")
        self.assertEqual(lines[4], "90,2,2,3")

    def test_map_click_undo(self):
        res = self.browser.eval("""(() => {
          const before = { lat: $("lat").value, lon: $("lon").value };
          map.fire("click", { lngLat: { lat: 3.5, lng: 101.5 },
                              point: { x: 10, y: 10 }, originalEvent: {} });
          const moved = { lat: $("lat").value, lon: $("lon").value };
          const shown = !$("undoMap").hidden;
          $("undoMap").click();
          return { before, moved, shown,
                   after: { lat: $("lat").value, lon: $("lon").value },
                   hidden: $("undoMap").hidden };
        })()""")
        self.assertNotEqual(res["moved"], res["before"])
        self.assertTrue(res["shown"])
        self.assertEqual(res["after"], res["before"])
        self.assertTrue(res["hidden"])

    def test_mobile_bottom_sheet(self):
        self.browser.cdp("Emulation.setDeviceMetricsOverride",
                         {"width": 400, "height": 800,
                          "deviceScaleFactor": 1, "mobile": False})
        try:
            res = self.browser.eval("""(() => {
              const s = getComputedStyle($("panel"));
              $("panelToggle").click();
              const collapsed = $("panel").classList.contains("collapsed");
              $("panelToggle").click();
              return { bottom: s.bottom, radius: s.borderTopLeftRadius,
                       collapsed };
            })()""")
        finally:
            self.browser.cdp("Emulation.clearDeviceMetricsOverride")
        self.assertEqual(res["bottom"], "0px")
        self.assertEqual(res["radius"], "14px")
        self.assertTrue(res["collapsed"])

    def test_panel_blocks_collapse(self):
        res = self.browser.eval("""(() => {
          const block = document.querySelector("#panel .block");
          const title = block.querySelector(".block-title");
          const body = block.querySelector(".grid2");
          title.click();
          const collapsed = block.classList.contains("collapsed");
          const hidden = getComputedStyle(body).display === "none";
          const expandedAttr = title.getAttribute("aria-expanded");
          const saved = JSON.parse(
            localStorage.getItem("rfgap_scenario_v1") || "{}");
          const savedCollapsed = saved.collapsedBlocks || [];
          title.click();
          return { collapsed, hidden, expandedAttr, savedCollapsed,
                   isButton: title.tagName === "BUTTON",
                   reopened: !block.classList.contains("collapsed"),
                   expanded: title.getAttribute("aria-expanded") };
        })()""")
        self.assertTrue(res["collapsed"])
        self.assertTrue(res["hidden"])
        self.assertEqual(res["expandedAttr"], "false")
        self.assertEqual(res["savedCollapsed"], [0])
        self.assertTrue(res["isButton"])
        self.assertTrue(res["reopened"])
        self.assertEqual(res["expanded"], "true")

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_editing_during_a_run_marks_the_result_stale(self):
        res = self.browser.eval("""(async () => {
          const band = $("band");
          band.value = "vhf";
          band.dispatchEvent(new Event("change", { bubbles: true }));
          $("maxrange").value = "2";
          $("azstep").value = "45";
          $("rstep").value = "1";
          $("alts").value = "2";
          $("run").click();
          // edit before the request can complete (same tick)
          const el = $("maxrange");
          el.value = "3";
          el.dispatchEvent(new Event("input", { bubbles: true }));
          const t0 = Date.now();
          while (Date.now() - t0 < 30000 &&
                 !$("status").textContent.startsWith("coverage done")) {
            await new Promise(r => setTimeout(r, 50));
          }
          return { done: $("status").textContent,
                   stale: $("resultBlock").classList.contains("stale"),
                   tag: $("gridTag").textContent,
                   role: $("progress").getAttribute("role") };
        })()""")
        self.assertTrue(res["done"].startswith("coverage done"))
        self.assertTrue(res["stale"])
        self.assertEqual(res["tag"], "stale")
        self.assertEqual(res["role"], "progressbar")

    def test_run_disabled_for_invalid_inputs(self):
        res = self.browser.eval("""(() => {
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          };
          type("freq", "");
          const off = $("run").disabled;
          type("freq", 127);
          const on = $("run").disabled;
          type("alts", "");
          const noAlt = $("run").disabled;
          type("alts", "2,300");
          return { off, on, noAlt, final: $("run").disabled };
        })()""")
        self.assertTrue(res["off"])
        self.assertFalse(res["on"])
        self.assertTrue(res["noAlt"])
        self.assertFalse(res["final"])

    def test_oversized_grid_is_blocked_before_the_request(self):
        res = self.browser.eval("""(() => {
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          };
          type("maxrange", 96);
          type("rstep", 1);
          type("alts", "2,300,3000,10000");
          type("azstep", 1);          // 360 azimuths: far over the limit
          const blocked = $("run").disabled;
          const hint = $("gridHint").textContent;
          type("azstep", 5);          // the reported scenario: now allowed
          return { blocked, hint, allowed: !$("run").disabled,
                   hintAfter: $("gridHint").textContent };
        })()""")
        self.assertTrue(res["blocked"])
        self.assertIn("grid too large", res["hint"])
        self.assertTrue(res["allowed"])
        self.assertEqual(res["hintAfter"], "")

    def test_blank_saved_band_falls_back_to_the_frequency(self):
        self.browser.eval("""(() => {
          const data = { band: "", freq: "122" };
          history.replaceState(null, "",
            "#" + encodeURIComponent(JSON.stringify(data)));
          location.reload();
          return true;
        })()""")
        self.assertTrue(self.browser.wait_for(
            'document.getElementById("band").value === "vhf"', timeout=30))

    def test_offline_style_shows_a_retry(self):
        res = self.browser.eval("""(async () => {
          const orig = window.fetch;
          window.fetch = () => Promise.reject(new Error("blocked"));
          const style = await chooseStyle();
          setMapNote();
          const note = $("mapNote").textContent;
          const hasRetry = !!$("retryBasemap");
          window.fetch = orig;
          mapOnline = true;
          setMapNote();
          return { style, note, hasRetry, restored: $("mapNote").textContent };
        })()""")
        self.assertEqual(res["style"], "./offline-style.json")
        self.assertIn("retry", res["note"])
        self.assertTrue(res["hasRetry"])
        self.assertIn("CARTO", res["restored"])

    def test_summary_renders_dash_for_unassessed_fractions(self):
        text = self.browser.eval("""(() => {
          state.coverage = {
            base: {lat: 3.0, lon: 101.0, alt_m: 10},
            gap_fraction: [{height_m: 2, gap_fraction: null,
                            covered_fraction: null, gap_cells: 0,
                            assessed_cells: 0}],
            notes: [],
          };
          renderSummary();
          return document.getElementById("summary").textContent;
        })()""")
        self.assertIn("-", text)
        self.assertNotIn("0.0%", text)
        self.assertNotIn("NaN", text)

    @unittest.skipUnless(HAS_DEM, "DEM tiles not cached")
    def test_profile_past_dem_edge_succeeds_with_note(self):
        res = self.browser.eval("""(async () => {
          const $ = (id) => document.getElementById(id);
          const type = (id, v) => {
            const el = $(id);
            el.value = String(v);
            el.dispatchEvent(new Event("input", {bubbles: true}));
          };
          const setBand = (v) => {
            const b = $("band");
            b.value = v;
            b.dispatchEvent(new Event("change", {bubbles: true}));
          };
          """ + WAIT_STATUS_JS + """
          setBand("uhf");
          type("lat", 5.4308);
          type("lon", 100.1929);
          type("tbearing", 254.3);
          type("trange", 64.8);
          $("runprofile").click();
          return {
            status: await waitStatus($("status")),
            notes: [...document.querySelectorAll("#budget .notes li")]
              .map(li => li.textContent),
            hasMargin: [...document.querySelectorAll("#budget .budget div")]
              .some(d => d.querySelector("span").textContent === "Margin"),
          };
        })()""")
        self.assertTrue(res["status"].startswith("profile done"), res["status"])
        self.assertTrue(res["hasMargin"])
        self.assertIn("path leaves the DEM coverage; missing terrain set to 0 m",
                      res["notes"])


if __name__ == "__main__":
    unittest.main()
