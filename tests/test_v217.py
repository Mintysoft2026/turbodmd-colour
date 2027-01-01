"""2.17.0: Display tests, panels that are swapped or upside down, System information, What's new on the
Firmware update page, and no switch for all the built-in feeds together. Tried on a brand-new board, on a
board carrying the settings file that the published 2.16.0 wrote, and on one that had that switch OFF."""
import io
import json
import os
import re
import shutil
import sys
import time
import types

import pytest
from PIL import Image

from rpi2dmd_plus import VERSION, WHATS_NEW, backend, diagnostics, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import DEFAULTS, Settings
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

HERE = os.path.dirname(__file__)
ROOT = os.path.join(HERE, "..")
SAVED = os.path.join(HERE, "data", "settings-saved-by-2.16.0.json")
FEEDS = ("feat_weather", "feat_news", "feat_football", "feat_countdown")
KEYS = ["colours", "slanted", "vertical", "shades"]
T = "/settings/tests"


@pytest.fixture(params=["new", "upgraded", "feeds were off"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(d / "settings.json"))
    elif request.param == "feeds were off":
        old = dict(json.load(open(SAVED)), builtin_on=False, feat_news=True, feat_football=True, football_key="K", football_on=True)
        (d / "settings.json").write_text(json.dumps(old))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    board = Board(app, "http://127.0.0.1:%d" % port, request.param != "new")
    board.kind = request.param
    return board


# ---------------- upgrading ----------------
def test_an_upgrade_keeps_everything_else(b):
    s = b.app.settings.snapshot()
    assert s["schema"] == 11 and "builtin_on" not in s and s["panel_swap"] is False and s["panel_picture"] == "normal"
    if b.up:
        old = json.load(open(SAVED))
        off = set(FEEDS) | {"football_on", "football_key"} if b.kind == "feeds were off" else set()
        assert {k for k in old if s.get(k) != old[k]} <= {"splash_on", "splash_secs", "written_by", "schema", "builtin_on"} | off
    if b.kind == "feeds were off":
        assert not any(s[k] for k in FEEDS) and not s["football_on"] and s["football_key"] == "K"
        assert not any(b.app.live.feature(f) for f in ("weather", "news", "football", "countdown"))
    if b.kind == "upgraded":
        assert s["feat_weather"] is True and b.app.live.feature("weather")
    again = Settings(b.app.settings.path).snapshot()
    assert again == s                                                                   # nothing more after a restart


def test_no_switch_for_all_the_built_in_feeds(b):
    s = b.app.settings
    p = b.page("/feeds/builtin")
    assert "All of the feeds below" not in p and "srow sup" not in p and p.count("<div class=srow>") == 6 and "value=builtin" not in p
    before = s.snapshot()
    b.post("/feeds/toggle", k="builtin", back="/feeds/builtin", on="0")                 # a page left open from before the update
    assert s.snapshot() == before
    s.update({k: False for k in FEEDS})
    assert "0 of 6 switched on" in b.page("/feeds")
    b.post("/feeds/toggle", k="b:countdown", back="/feeds/builtin", on="1")
    assert s["feat_countdown"] is True and "1 of 6 switched on" in b.page("/feeds")


# ---------------- Display tests ----------------
def test_the_four_tests(b):
    assert "Display tests" in b.page("/diag") and "Panel tests" not in b.page("/diag")
    p = b.page(T)
    assert re.findall(r"<option value=(\w+)", p) == KEYS
    for words in ("<div class=title>Display tests</div>", "Detects dead pixels, a missing colour, or a weak power supply", "Detects missing, doubled, or muddled rows",
                  "Detects a smeared or wobbly display", "Detects missing dim areas or flickering",
                  "To fix: switch off, push the ribbon cables fully in at both ends, and check the power leads. Dead pixels can only be fixed by replacing the panel.",
                  "To fix: switch off, then push the ribbon cables fully in at both ends. If that doesn't help, try a new ribbon cable.",
                  "If that doesn't help, raise Signal slowdown by 1.", "To fix missing dim areas: set Colour depth to 11, or check the ribbon cables.",
                  "To fix flickering: check the power leads and the power supply.", ">Start test</button>"):
        assert words in p, words
    assert p.count("Save restarts the display (about 15 seconds).") == 2 and p.index("To fix missing dim") < p.index("To fix flickering")
    for gone in ("You should see", "If not", "Show logo", "Address line", "Panel tests", "Stop test</button>"):
        assert gone not in p, gone


def test_one_button_starts_and_stops(b):
    e = b.app.engine
    for k in KEYS:
        _, p, url = b.post(T, t=k, a="start")
        assert url.endswith(T + "?t=" + k) and e.test_running()[0] == k and ">Stop test</button>" in p and 'class="send run"' in p
        assert "<option value=%s selected>" % k in p and "<div class=tdet data-t=%s>" % k in p
        _, p, _ = b.post(T, t=k, a="stop")
        assert e.test_running() == ("", 0) and ">Start test</button>" in p
    b.post(T, t="colours", a="start")
    e.test.t0 -= 30.1                                                                   # the 30 seconds are over
    assert e.test_running() == ("", 0) and ">Start test</button>" in b.page(T)
    e.stop_test()
    for bad in ("<script>", "rowA", "logo"):
        e.run_test(bad)
        assert e.test is None
    b.post("/action", a="test", t="nonsense")
    assert e.test is None and b.get(T + "/picture?t=nonsense")[0] == 404


def test_what_the_tests_draw():
    size, d = (128, 32), screens.draw_test
    assert [d("colours", size, 32, ms).getpixel((5, 5)) for ms in (0, 7600, 15100, 22600, 29999, 40000)] == [
        (255, 0, 0), (0, 255, 0), (0, 0, 255)] + [(255, 255, 255)] * 3
    for size, rows in (((128, 32), 32), ((128, 64), 64), ((64, 32), 32), ((192, 64), 32), ((256, 64), 64)):
        img, half = d("slanted", size, rows), rows // 2
        for y in range(size[1]):
            lit = [x for x in range(size[0]) if img.getpixel((x, y)) != (0, 0, 0)]
            r = y % half
            assert lit == list(range(r * size[0] // half, (r + 1) * size[0] // half)) and lit, (size, y)
        assert {x for x in range(size[0]) if d("vertical", size, rows).getpixel((x, 3)) != (0, 0, 0)} == set(range(0, size[0], 8))
    img = d("shades", (128, 32), 32)
    assert [img.getpixel((i * 16 + 3, 3)) for i in range(8)] == [(v, 0, 0) for v in (8, 16, 32, 56, 90, 140, 200, 255)]
    assert [img.getpixel((120, y)) for y in (3, 11, 19, 27)] == [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]


def test_the_page_shows_what_the_panel_shows(b):
    import base64
    import urllib.request
    for k in KEYS:
        r = urllib.request.Request(b.base + T + "/picture?t=%s&ms=15000" % k)
        r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + b.pw).encode()).decode())
        img = Image.open(io.BytesIO(urllib.request.urlopen(r).read())).convert("RGB")
        assert img.tobytes() == screens.TestScreen(b.app, k).frame(15000).tobytes()


def test_a_setting_on_the_page_of_its_test(b, monkeypatch):
    app, s, restarts = b.app, b.app.settings, []
    monkeypatch.setattr(app.updater, "restart", lambda: restarts.append(1))
    app.simulate = False
    old = s["gpio_slowdown"]
    _, p, url = b.post(T, a="set", t="vertical", gpio_slowdown=str(old))                # nothing changed: nothing restarts
    assert not restarts and url.endswith("?t=vertical")
    _, p, _ = b.post(T, a="set", t="vertical", gpio_slowdown=str(old + 1), pwm_bits="3")
    assert s["gpio_slowdown"] == old + 1 and s["pwm_bits"] == 11 and restarts == [1]
    assert "<p>Restarting with the new setting(s)</p>" in p and "15;url=/settings/tests?t=vertical" in p
    b.post(T, a="set", t="shades", pwm_bits="9")
    assert s["pwm_bits"] == 9 and restarts == [1, 1] and '<option value="9" selected>' in b.page(T + "?t=shades")
    b.post(T, a="set", t="shades", pwm_bits="rubbish")
    b.post(T, a="set", t="colours", pwm_bits="4", gpio_slowdown="0")
    assert s["pwm_bits"] == 9 and s["gpio_slowdown"] == old + 1 and restarts == [1, 1]
    app.simulate = True


# ---------------- swapped and upside-down panels ----------------
def numbered(W=128, H=32):
    img = Image.new("RGB", (W, H))
    img.putdata([(x, y, 7) for y in range(H) for x in range(W)])
    return img


def test_the_picture_for_panels_that_are_fitted_differently():
    img = numbered()
    at = lambda swap, pic, x, y, i=img, c=64: backend.as_fitted(i, c, 32, swap, pic).getpixel((x, y))[:2]
    assert at(False, "normal", 5, 3) == (5, 3)
    assert at(True, "normal", 5, 3) == (69, 3) and at(True, "normal", 70, 3) == (6, 3)
    assert at(False, "upside", 0, 0) == (127, 31)
    assert at(False, "left", 0, 0) == (63, 31) and at(False, "left", 64, 0) == (64, 0)
    assert at(False, "right", 0, 0) == (0, 0) and at(False, "right", 64, 0) == (127, 31)
    # wired the other way round, the left panel as you look at it is the second one on the cable
    assert at(True, "left", 64, 0) == (63, 31) and at(True, "left", 0, 0) == (64, 0)
    assert img.tobytes() == numbered().tobytes()                                        # the web page's picture is not touched
    tall = numbered(128, 64)
    assert at(False, "left", 0, 0, tall) == (63, 31) and at(False, "left", 0, 32, tall) == (63, 63)
    assert at(True, "normal", 0, 0, numbered(192)) == (128, 0)
    one = numbered(64)
    assert at(True, "left", 0, 0, one) == (63, 31)


@pytest.fixture
def fake_matrix(monkeypatch):
    class Canvas:
        brightness = 100

        def SetImage(self, img):
            self.img = img.copy()

        def Clear(self):
            self.img = None

    class Matrix:
        def __init__(self, options):
            self.width, self.height, self.sent = options.cols * options.chain_length, options.rows * options.parallel, []

        def CreateFrameCanvas(self):
            return Canvas()

        def SwapOnVSync(self, c):
            self.sent.append(c.img)
            return c

    m = types.ModuleType("rgbmatrix")
    m.RGBMatrix, m.RGBMatrixOptions = Matrix, type("O", (), {})
    monkeypatch.setitem(sys.modules, "rgbmatrix", m)


def test_the_two_choices_reach_the_panel_at_once(tmp_path, fake_matrix):
    s = Settings(str(tmp_path / "settings.json"))
    be = backend.MatrixBackend(s, None)
    img = numbered()
    be.show(img, 50)
    assert be.matrix.sent[-1].tobytes() == img.tobytes()
    plain = be.last_png(1)
    s.update({"panel_swap": True, "panel_picture": "upside"})
    be.show(img, 50)
    assert len(be.matrix.sent) == 2 and be.matrix.sent[-1].getpixel((0, 0))[:2] == (63, 31) and be.last_png(1) == plain
    be.show(img, 50)
    assert len(be.matrix.sent) == 2                                                     # the same picture is still not sent again
    be.show(img, 0)                                                                     # and a dark panel stays dark
    assert be.matrix.sent[-1] is None


def test_the_hardware_page(b, monkeypatch):
    s, restarts = b.app.settings, []
    monkeypatch.setattr(b.app.updater, "restart", lambda: restarts.append(1))
    b.app.simulate = False
    p = b.page("/settings/panel")
    assert "<span>Left and right panels</span>" in p and "<span>Picture</span>" in p and "Right panel upside down" in p
    same = {k: str(s[k]) for k in ("panel_cols", "panel_rows", "panel_chain", "panel_parallel", "rgb_order", "hardware_mapping")}
    b.post("/settings/panel", panel_swap="1", panel_picture="left", **same)
    assert s["panel_swap"] is True and s["panel_picture"] == "left" and not restarts     # no restart for these
    assert '<option value="1" selected>Swapped over' in b.page("/settings/panel")
    assert "Panels: swapped over, picture left" in b.page("/diag/report")
    b.post("/settings/panel", panel_swap="0", panel_picture="sideways", **same)
    assert s["panel_swap"] is False and s["panel_picture"] == "left"
    b.post("/settings/panel/more", gpio_slowdown="4")                                   # the other page leaves them alone
    assert s["panel_picture"] == "left" and restarts == [1]
    b.app.simulate = True


# ---------------- System information ----------------
def test_system_information(b, monkeypatch):
    files = {"/sys/firmware/devicetree/base/model": "Raspberry Pi 4 Model B Rev 1.5", "/sys/firmware/devicetree/base/serial-number": "100000001122a027",
             "/sys/class/thermal/thermal_zone0/temp": "48312", "/sys/block/mmcblk0/size": "62333952", "/sys/class/rtc/rtc0/name": "rtc-ds1307 1-0068",
             "/proc/meminfo": "MemTotal:  3884360 kB\nMemAvailable: 3000000 kB", "/etc/os-release": 'NAME="Debian"\nPRETTY_NAME="Debian GNU/Linux 13 (trixie)"',
             "/proc/net/route": "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\nwlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\n"}
    monkeypatch.setattr(system, "read", lambda p, default="": files.get(p, default))
    monkeypatch.setattr(system, "rtc_present", lambda: True)
    got = {"wifi": ("Home", -58), "power": (0, []), "synced": True, "restarts": 0}
    monkeypatch.setattr(b.app.webuse.readings, "recent", lambda: got)
    rows = dict(diagnostics.system_information(b.app))
    assert rows["Raspberry Pi"] == "4 Model B Rev 1.5" and rows["Memory"] == "4 GB" and rows["Serial number"] == "100000001122a027"
    assert rows["Card size"] == "32 GB" and rows["Temperature"] == "48\u00b0C" and rows["Power supply"] == "No low-voltage warnings"
    assert rows["Network"] == "Wi-Fi (-58 dBm)" and rows["Clock chip"] == "DS1307" and rows["Operating system"] == "Debian GNU/Linux 13 (trixie)"
    assert rows["Panels"] == "2, each 64 x 32" and rows["System type"] in ("64-bit", "32-bit") and rows["Kernel"] and rows["Python"].startswith("3.")
    p = b.page("/diag/system")
    assert "System information" in b.page("/diag") and all(k in p for k in rows)
    got["power"] = (0x50000, [])
    files["/proc/net/route"] += "eth0\t00000000\t0101A8C0\t0003\t0\t0\t100\n"
    monkeypatch.setattr(system, "rtc_present", lambda: False)
    rows = dict(diagnostics.system_information(b.app))
    assert rows["Power supply"] == "Low voltage since start-up" and rows["Network"] == "Cable" and "Clock chip" not in rows
    got["power"] = (0x50005, [])
    assert dict(diagnostics.system_information(b.app))["Power supply"] == "Low voltage now"


def test_system_information_where_nothing_can_be_read(b, monkeypatch):
    monkeypatch.setattr(system, "read", lambda p, default="": default)
    monkeypatch.setattr(system, "disk", lambda p="/": (None, None))
    monkeypatch.setattr(system, "rtc_present", lambda: False)
    monkeypatch.setattr(b.app.webuse.readings, "recent", lambda: {"wifi": (None, None), "power": (None, []), "synced": False, "restarts": None})
    rows = dict(diagnostics.system_information(b.app))
    assert rows["Memory"] == rows["Card size"] == rows["Temperature"] == rows["Serial number"] == "Unknown" and rows["Network"] == "Not connected"
    assert "System information" in b.page("/diag/system")


# ---------------- Firmware update, About, Weather ----------------
def test_whats_new_is_the_summary_of_the_release_notes():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import feed_notes
    finally:
        sys.path.pop(0)
    lines = feed_notes.summary(open(os.path.join(ROOT, "release-notes", "v%s.md" % VERSION)).read()).split("\n")
    assert [ln for ln in lines if ln != feed_notes.OTHER] == list(WHATS_NEW) and len(WHATS_NEW) <= 4
    assert all(len(ln) <= feed_notes.MAX_SUMMARY_CHARS for ln in WHATS_NEW)


def test_whats_new_is_always_on_the_page(b):
    p = b.page("/updates")
    assert p.index("Firmware version <b>%s</b> installed" % VERSION) < p.index("What's new") < p.index("<div id=fw>")
    for t in WHATS_NEW:
        assert "<li>%s</li>" % t.replace("'", "&#x27;") in p


def test_words_and_logo(b):
    assert "Location displayed on panel" in b.page("/feeds/set?f=weather") and "Place name on the panel" not in b.page("/feeds/set?f=weather")
    assert "min(80vw,var(--lw))" in b.page("/info") and "--lw" not in b.page("/")
    assert DEFAULTS["panel_picture"] == backend.PICTURES[0]
