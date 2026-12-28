"""Family 2.0 checks: names, the settings move from 1.x, update safety and the shared style."""
import base64
import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

import rpi2dmd_plus
from rpi2dmd_plus import diagnostics, screens, system, updates, wifi
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import SCHEMA, Settings
from rpi2dmd_plus.web.server import WebServer

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import feed_notes  # noqa: E402

# SHA-256 of family.css. The same file, with the same value, is in the turbodmd repository
# (firmware/Runboard/family.css). If you change the file, change it in BOTH and update BOTH numbers.
FAMILY_CSS_SHA256 = "c67f7a4772b3759903b62f094a8579bdf2ea9f4750b12d1377b3ed02f03fbe99"
TABS_JS_SHA256 = "5064411e852e79cf908dc27a7caf9957b0a0b3572057e76ce9fc7065a1e4765f"         # tabs.js, shared in the same way


def test_names():
    assert rpi2dmd_plus.VERSION.startswith("2.") and rpi2dmd_plus.PRODUCT == "turbodmd-colour"
    assert system.board_id().startswith("TC-") and len(system.board_id()) == 9
    assert wifi.HOTSPOT == "TurboDMD-Colour-Setup"
    assert os.path.exists(os.path.join(ROOT, "release-notes", "v%s.md" % rpi2dmd_plus.VERSION))


def test_family_css_is_the_shared_file():
    p = os.path.join(ROOT, "rpi2dmd_plus", "web", "static", "family.css")
    assert hashlib.sha256(open(p, "rb").read()).hexdigest() == FAMILY_CSS_SHA256


def old_file(tmp_path, **kw):
    p = tmp_path / "settings.json"
    d = {"hostname": "turbodmd", "openweather_key": "KEY-12345", "admin_password": "my-own-pass", "brightness": 42,
         "gif_off": ["Halloween"]}
    d.update(kw)
    p.write_text(json.dumps(d))
    return p


def test_settings_from_1_1_0_are_backed_up_and_renamed(tmp_path):
    p = old_file(tmp_path)
    before = p.read_text()
    s = Settings(str(p))
    assert s["hostname"] == "turbodmd-colour" and s["hostname_apply"] is True and s["schema"] == SCHEMA
    # everything else is untouched
    assert s["openweather_key"] == "KEY-12345" and s["admin_password"] == "my-own-pass" and s["brightness"] == 80      # 2.5.0 sets every upgraded board to 80%
    assert s["gif_off"] == ["Halloween"]
    b = tmp_path / ("settings.before-schema-%d.json" % SCHEMA)
    assert b.read_text() == before
    assert stat.S_IMODE(os.stat(b).st_mode) == 0o600
    assert any("turbodmd-colour.local" in m for m in s.migrated)
    # second start: nothing more to do, the backup is not overwritten
    s.update({"brightness": 50})
    s2 = Settings(str(p))
    assert s2.migrated == [] and b.read_text() == before and s2["brightness"] == 50


def test_a_name_you_chose_is_kept(tmp_path):
    s = Settings(str(old_file(tmp_path, hostname="games-room")))
    assert s["hostname"] == "games-room" and s["hostname_apply"] is False and s["schema"] == SCHEMA


def test_new_board_needs_no_migration(tmp_path):
    s = Settings(str(tmp_path / "settings.json"))
    assert s["hostname"] == "turbodmd-colour" and not s["hostname_apply"] and s.migrated == []
    assert not list(tmp_path.glob("*before-schema*"))


def test_app_applies_the_new_name_once(tmp_path):
    old_file(tmp_path)
    app = App(str(tmp_path), str(tmp_path / "media"), simulate=True)
    assert app.settings["hostname_apply"] is True
    # the part of App.start that deals with the name (start() itself opens network ports)
    src = open(os.path.join(ROOT, "rpi2dmd_plus", "app.py")).read()
    assert 'if self.settings["hostname_apply"]:' in src
    app.settings.update({"hostname": "turbodmd-colour", "hostname_apply": False})
    assert json.load(open(tmp_path / "settings.json"))["hostname_apply"] is False
    assert any("before updating" in l for l in app.log.lines(20))


def test_product_check():
    assert updates.product_ok({"version": "2.0.0"})                      # feeds from before 2.0.0
    assert updates.product_ok({"product": "turbodmd-colour"})
    assert not updates.product_ok({"product": "turbodmd"})


class FakeEngine:
    def set_progress(self, *a):
        pass

    def busy(self):
        return False


class FakeApp:
    def __init__(self, d, url=""):
        self.state_dir = str(d)
        self.settings = {"update_url": url, "auto_update": True, "skip_version": ""}
        self.engine = FakeEngine()
        self.lines = []

        class L:
            def add(_, t):
                self.lines.append(t)
        self.log = L()


def test_feed_for_another_product_is_refused(tmp_path):
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps({"product": "turbodmd", "version": "9.9.9", "package": "http://x/y.tar.gz"}))
    app = FakeApp(tmp_path, feed.as_uri())
    u = updates.Updater(app, str(tmp_path / "opt"))
    assert not u.check() and "different product" in u.error and not u.available()
    feed.write_text(json.dumps({"product": "turbodmd-colour", "version": "9.9.9", "package": "http://x/y.tar.gz"}))
    assert u.check() and u.available()


def test_failed_update_leaves_nothing_behind(tmp_path):
    app = FakeApp(tmp_path)
    (tmp_path / "rpi2dmd-update-old").mkdir()                    # left by an earlier failure
    (tmp_path / "rpi2dmd-update-old" / "pkg.tar.gz").write_bytes(b"x" * 100)
    (tmp_path / "opt" / "versions" / ".new-abc").mkdir(parents=True)
    (tmp_path / "opt" / "versions" / "1.1.0").mkdir()
    u = updates.Updater(app, str(tmp_path / "opt"))
    assert not (tmp_path / "rpi2dmd-update-old").exists() and not (tmp_path / "opt" / "versions" / ".new-abc").exists()
    assert u.installed() == ["1.1.0"]
    bad = tmp_path / "bad.tar.gz"
    bad.write_bytes(b"not a package")
    u._install({"version": "2.0.1", "package": bad.as_uri(), "sha256": "0" * 64})
    assert "checksum" in u.error and not u.busy
    assert [n for n in os.listdir(tmp_path) if n.startswith("rpi2dmd-update-")] == []
    u._install({"version": "2.0.1", "product": "turbodmd", "package": bad.as_uri()})
    assert "different product" in u.error


def test_feed_notes_keep_wrapped_bullets_whole():
    text = "# Title\n\n## Part\n- **First** thing that\n  runs over two lines.\n- Second `thing`\n\nA paragraph.\n  not a bullet\n* Third\n"
    assert feed_notes.summary(text) == "First thing that runs over two lines; Second thing; Third"
    assert len(feed_notes.summary("- " + "word " * 400)) <= feed_notes.MAX_CHARS
    notes = open(os.path.join(ROOT, "release-notes", "v2.5.0.md")).read()
    assert feed_notes.summary(notes).count(";") >= 2


def test_long_hotspot_name_fits_the_panel(tmp_path):
    from rpi2dmd_plus.fonts import text_width
    assert text_width(wifi.HOTSPOT) <= 128 and text_width("WIFI SETUP: JOIN") <= 128
    app = App(str(tmp_path), str(tmp_path / "media"), simulate=True)
    img = screens.SetupScreen(app, wifi.HOTSPOT).frame(0)
    assert img.size == (128, 32) and img.getbbox() is not None


# ---------------- web pages ----------------
@pytest.fixture(scope="module")
def web(tmp_path_factory):
    d = tmp_path_factory.mktemp("state")
    app = App(str(d), str(d / "media"), simulate=True)
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.2)
    return app, "http://127.0.0.1:%d" % port


def get(url, pw="turbodmd"):
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + pw).encode()).decode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_same_menu_on_every_page(web):
    _, base = web
    want = ["Home", "Settings", "Firmware<br>update", "About"]          # 2.9.0: four tabs, at the bottom
    import re
    for p in ("/", "/display", "/feeds", "/files", "/wifi", "/updates", "/diag", "/info", "/settings"):
        code, body = get(base + p)
        assert code == 200
        nav = body.split("<nav>")[1].split("</nav>")[0]
        assert re.findall(r"<span>(.*?)</span></a>", nav) == want and body.index("</main>") < body.index("<nav>"), p
        assert "/static/family.css" in body and "TurboDMD Colour v2." in body and " · TC-" in body, p


def test_home_warns_until_password_changed_and_shows_updates(web):
    app, base = web
    code, body = get(base + "/")
    assert "Change the board password" in body and "is available" not in body
    app.updater.latest = {"version": "9.9.9", "package": "x", "notes": "n"}
    assert "Version 9.9.9 is available" in get(base + "/")[1]
    app.updater.latest = None
    app.settings.update({"admin_password": "something-else"})
    code, body = get(base + "/", pw="something-else")
    assert code == 200 and "Change the board password" not in body
    app.settings.update({"admin_password": "turbodmd"})


def test_report_counts_only_folders_that_play(web):
    from PIL import Image
    app, base = web
    for f in ("Halloween", "Pinball"):
        os.makedirs(os.path.join(app.media_dir, "gif", f), exist_ok=True)
        Image.new("RGB", (8, 8)).save(os.path.join(app.media_dir, "gif", f, "A.gif"))
    app.library.scan()
    app.settings.update({"gif_off": ["Halloween"]})
    rep = diagnostics.report(app)
    assert "Animations: 2 in 2 folders (1 in rotation)" in rep
    assert "Scoreboard" not in rep and "Board ID: TC-" in rep and "Network name: turbodmd-colour.local" in rep
    code, body = get(base + "/diag.txt")
    assert code == 200 and "Scoreboard" not in body


def test_password_with_a_stray_space_is_refused(web):
    import urllib.parse
    app, base = web

    def change(p1, p2):
        req = urllib.request.Request(base + "/settings/password", data=urllib.parse.urlencode({"p1": p1, "p2": p2}).encode())
        req.add_header("Authorization", "Basic " + base64.b64encode(b"admin:turbodmd").decode())
        with urllib.request.urlopen(req) as r:
            return r.read().decode()
    assert "NOT changed: the board password has a space" in change("secret1 ", "secret1 ")
    assert "NOT changed: the two board passwords" in change("secret1", "secret2")
    assert "NOT changed: the board password needs" in change("abc", "abc")
    assert app.settings["admin_password"] == "turbodmd"
    assert "Board password changed." in change("secret1", "secret1") and app.settings["admin_password"] == "secret1"
    app.settings.update({"admin_password": "turbodmd"})
