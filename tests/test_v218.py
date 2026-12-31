"""2.18.0: Export all settings (in place of Settings readout), and the web address on the About page. Tried on a
brand-new board and on a board carrying the settings file that the published 2.17.0 wrote."""
import html
import json
import os
import re
import shutil
import time

import pytest

from rpi2dmd_plus import VERSION, diagnostics, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import DEFAULTS, SECRET_KEYS, Settings
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.17.0.json")
E = "/diag/export"


@pytest.fixture(params=["new", "upgraded"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param == "upgraded":
        shutil.copy(SAVED, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.1)
    return Board(app, "http://127.0.0.1:%d" % port, request.param != "new")


def boxes(b):
    p = b.page(E)
    return [html.unescape(re.search(r"<textarea id=%s[^>]*>(.*?)</textarea>" % i, p, re.S).group(1)) for i in ("rep", "chg")]


def test_an_upgrade_changes_nothing(b):
    s = b.app.settings.snapshot()
    if b.up:
        old = json.load(open(SAVED))
        assert {k for k in set(old) | set(s) if s.get(k) != old.get(k)} <= {"written_by"} | {"feat_spotify", "spotify_id", "spotify_token", "spotify_at"} | {"spotify_cover", "spotify_bar"} | {      # new in 2.19.0 and after 2.20.0
            "feat_sonos", "sonos_id", "sonos_secret", "sonos_token", "sonos_at", "sonos_cover", "sonos_bar"} | {"mini_clock_colour", "news_text_colour", "countdown_text_colour", "spotify_text_colour", "sonos_text_colour"}      # 2.22.0
    assert Settings(b.app.settings.path).snapshot() == s


def test_the_whole_list_and_the_short_one(b):
    s = b.app.settings
    s.update({"brightness": 65, "weather_place": "LEEDS"})
    full, mail = boxes(b)
    lines = dict(ln.split(": ", 1) for ln in full.splitlines() if ": " in ln)
    assert set(s.snapshot()) <= set(lines) and lines["Version"] == "v" + VERSION and lines["Board ID"] == system.board_id()
    for t in (full, mail):
        assert "brightness: 65\n" in t and "weather_place: LEEDS\n" in t and "Wi-Fi name: " in t
    assert "panel_cols: 64" in full and "panel_cols" not in mail and "written_by" not in mail and "schema" not in mail
    changed = {ln.split(": ")[0] for ln in mail.split("changed:\n")[1].splitlines()}
    assert changed == {k for k, v in s.snapshot().items() if v != DEFAULTS.get(k)} - diagnostics.BOOKKEEPING


def test_a_board_as_it_came_says_so(tmp_path, b):
    if not b.up:
        assert boxes(b)[1].endswith("Settings that have been changed:\n(none)\n")


def test_no_password_or_key_gets_out(b):
    b.app.settings.update(dict({k: "SECRET-" + k for k in SECRET_KEYS if k != "admin_password"}, old_api_key="SECRET-old", mqtt_user="paul",
                               news_url="https://me:SECRET-1@example.com/rss?token=SECRET-2#SECRET-3", ha_url="http://192.168.1.5:8123"))
    p = b.page(E)
    assert "SECRET" not in p and b.pw + "\n" not in p
    full, mail = boxes(b)
    for t in (full, mail):
        assert "football_key: (set, hidden)" in t and "old_api_key: (set, hidden)" in t and "ha_token: (set, hidden)" in t
        assert "news_url: https://(hidden)@example.com/rss?(hidden)\n" in t and "ha_url: http://192.168.1.5:8123\n" in t
    assert "admin_password: (set, hidden)" in full
    b.app.settings.update({"admin_password": "SECRET-admin"})
    assert "SECRET" not in diagnostics.export_settings(b.app) + diagnostics.export_settings(b.app, email=True)


def test_the_email_stays_short_and_the_page_does_not(b):
    names = ["sensor.room_%03d_temperature" % i for i in range(200)]
    b.app.settings.update({"ha_on": names, "ha_removed": names, "ha_names": {n: "ROOM" for n in names}, "feed_items_off": names,
                           "countdown_name": "X" * 400, "weather_place": "</textarea><script>alert(1)</script>"})
    full, mail = boxes(b)
    assert names[-1] in full and "</textarea><script>alert(1)" in full and "<script>alert(1)" not in b.page(E)
    assert len(mail) < 2000 and "(shortened)" in mail
    b.app.settings.update({k: "Y" * 140 for k in ("news_url", "mqtt_host", "mqtt_user", "clock_font", "date_font", "theme", "panel_type", "pixel_mapper", "led_extra_options")})
    _, mail = boxes(b)
    assert len(mail) < 2000 and "more left out: Copy on the page has the full list)" in mail


def test_the_page(b):
    p = b.page(E)
    assert "<div class=title>Export all settings</div>" in p and ">Send to support@mintysoft.co.uk</button>" in p and ">Copy</button>" in p
    assert "mailto:support@mintysoft.co.uk?subject=" in p and "The email includes your Wi-Fi name and location." in p
    assert "readout" not in b.page("/diag") and "<b>Export all settings</b>" in b.page("/diag")
    assert "Export all settings" in b.page("/diag/readout")                       # its address before


def test_about(b):
    p = b.page("/info")
    assert "<p class=m><a href=https://www.mintysoft.co.uk/turbodmd-colour>www.mintysoft.co.uk/turbodmd-colour</a></p>" in p
    assert "by <a" not in p and "<a class=mint href=https://www.mintysoft.co.uk>" in p
