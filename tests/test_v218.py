"""2.18.0: every setting in a list (from 2.23.0 at the end of the Status report, with a short email), and the web address on the About page. Tried on a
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
E = "/diag/report"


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
    return [html.unescape(re.search(r"<textarea id=%s[^>]*>(.*?)</textarea>" % i, p, re.S).group(1)) for i in ("rep", "short")]


def test_an_upgrade_changes_nothing(b):
    s = b.app.settings.snapshot()
    if b.up:
        old = json.load(open(SAVED))
        assert {k for k in set(old) | set(s) if s.get(k) != old.get(k)} <= {"written_by", "splash_on", "splash_secs"} | {"feat_spotify", "spotify_id", "spotify_token", "spotify_at"} | {"spotify_cover", "spotify_bar"} | {      # new in 2.19.0 and after 2.20.0
            "feat_sonos", "sonos_id", "sonos_secret", "sonos_token", "sonos_at", "sonos_cover", "sonos_bar"} | {"mini_clock_colour", "news_text_colour", "countdown_text_colour", "spotify_text_colour", "sonos_text_colour"}      # 2.22.0
    assert Settings(b.app.settings.path).snapshot() == s


def test_the_whole_list_and_the_short_one(b):
    s = b.app.settings
    s.update({"brightness": 65, "weather_place": "LEEDS"})
    full, mail = boxes(b)
    lines = dict(ln.split(": ", 1) for ln in full.splitlines() if ": " in ln)
    assert set(s.snapshot()) <= set(lines) and lines["Version"] == "v" + VERSION and lines["Board ID"] == system.board_id()
    for t in (full, mail):
        assert "\nWi-Fi: " in t and "\nMemory: " in t
    assert "brightness: 65\n" in full and "weather_place: LEEDS\n" in full and "brightness: 65\n" in mail
    assert full.index("Recent events") < full.index("\n\nAll settings:\n") and "Recent events" not in mail
    assert b.page("/diag.txt").split("All settings:")[1] == full.split("All settings:")[1]
    assert "panel_cols: 64" in full and "panel_cols" not in mail and "written_by" not in mail and "schema" not in mail
    changed = {ln.split(": ")[0] for ln in diagnostics.export_settings(b.app, 5000).split("changed:\n")[1].splitlines()}
    assert changed == {k for k, v in s.snapshot().items() if v != DEFAULTS.get(k)} - diagnostics.BOOKKEEPING


def test_a_board_as_it_came_says_so(tmp_path, b):
    if not b.up:
        assert boxes(b)[1].split("Settings that have been changed:\n")[1].startswith("(none)\n")


def test_no_password_or_key_gets_out(b):
    b.app.settings.update(dict({k: "SECRET-" + k for k in SECRET_KEYS if k != "admin_password"}, old_api_key="SECRET-old", mqtt_user="paul",
                               news_url="https://me:SECRET-1@example.com/rss?token=SECRET-2#SECRET-3", ha_url="http://192.168.1.5:8123"))
    p = b.page(E)
    assert "SECRET" not in p
    full, mail = boxes(b)
    for t in (full, diagnostics.export_settings(b.app, 5000)):
        assert "football_key: (set, hidden)" in t and "old_api_key: (set, hidden)" in t and "ha_token: (set, hidden)" in t
        assert "news_url: https://(hidden)@example.com/rss?(hidden)\n" in t and "ha_url: http://192.168.1.5:8123\n" in t
    assert "admin_password: (set, hidden)" in full
    b.app.settings.update({"admin_password": "SECRET-admin"})
    assert "SECRET" not in diagnostics.report(b.app) + diagnostics.email_report(b.app, [])


def test_the_email_stays_short_and_the_page_does_not(b):
    names = ["sensor.room_%03d_temperature" % i for i in range(200)]
    b.app.settings.update({"ha_on": names, "ha_removed": names, "ha_names": {n: "ROOM" for n in names}, "feed_items_off": names,
                           "countdown_name": "X" * 400, "weather_place": "</textarea><script>alert(1)</script>"})
    full, mail = boxes(b)
    assert names[-1] in full and "</textarea><script>alert(1)" in full and "<script>alert(1)" not in b.page(E)
    assert len(mail) <= 1700 and "(shortened)" in diagnostics.export_settings(b.app, 1500)
    b.app.settings.update({k: "Y" * 140 for k in ("news_url", "mqtt_host", "mqtt_user", "clock_font", "date_font", "theme", "panel_type", "pixel_mapper", "led_extra_options")})
    _, mail = boxes(b)
    assert len(mail) <= 1700 and " more left out)" in mail


def test_the_email_has_the_problems_first(b):
    probs = ["The Wi-Fi signal is very weak (-84 dBm).", "x" * 490, "y" * 50]
    mail = diagnostics.email_report(b.app, probs)
    assert mail.startswith("Problems found:\n- The Wi-Fi signal is very weak (-84 dBm).\n- (more on the page)\n\nBoard ID: ") and len(mail) <= 1700
    assert diagnostics.email_report(b.app, []).startswith("No problems found\n\nBoard ID: ")
    assert mail.endswith("Download on the Status report page has everything.)\n")


def test_the_page(b):
    p = b.page(E)
    assert "<div class=title>Status report</div>" in p and ">Send report by email</button>" in p and ">Copy</button>" in p and ">Download</a>" in p
    assert "mailto:support@mintysoft.co.uk?subject=" in p
    assert "Your Wi-Fi, board and broker passwords and your private keys are hidden. Your Wi-Fi name and location are included." in p
    assert "Export all settings" not in b.page("/diag")
    for old in ("/diag/export", "/diag/readout"):                       # its addresses before
        assert "<div class=title>Status report</div>" in b.page(old)


def test_about(b):
    p = b.page("/info")
    assert "<p class=m><a href=https://www.mintysoft.co.uk/turbodmd-colour>www.mintysoft.co.uk/turbodmd-colour</a></p>" in p
    assert "by <a" not in p and "<a class=mint href=https://www.mintysoft.co.uk>" in p
