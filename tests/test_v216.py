"""2.16.0: the licence, the rules for the names and logos, and the logos in a folder of their own. Tried on a brand-new
board and on a board carrying the settings file that the published 2.15.2 wrote."""
import json
import os
import shutil
import time
import urllib.error
import urllib.request

import pytest

from rpi2dmd_plus import logo, VERSION, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web import server
from test_v26 import free_port
from test_v28 import Board

HERE = os.path.dirname(__file__)
ROOT = os.path.join(HERE, "..")
SAVED_BY_2_15_2 = os.path.join(HERE, "data", "settings-saved-by-2.15.2.json")
LOGOS = {"logo.webp", "by-mintysoft.webp", "icon.png", "icon-192.png", "icon-512.png"}


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.15.2"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_15_2, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    server.WebServer(app, port).start()
    time.sleep(0.1)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def test_an_upgrade_keeps_everything(b):
    if b.up:
        old, s = json.load(open(SAVED_BY_2_15_2)), b.app.settings.snapshot()
        assert {k for k in old if s.get(k) != old[k]} <= {"splash_on", "splash_secs", "written_by", "schema", "builtin_on"}


def test_logos_keep_their_addresses(b):
    for f in LOGOS:
        with urllib.request.urlopen(b.base + "/static/" + f) as r:
            assert r.read() == open(os.path.join(server.BRANDING, f), "rb").read(), f
    assert urllib.request.urlopen(b.base + "/apple-touch-icon.png").status == 200
    assert screens.splash_image((128, 32)).size == (128, 32)
    for bad in ("/static/../__init__.py", "/static/%2e%2e/__init__.py", "/static/nothing.png"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(b.base + bad)
        assert e.value.code == 404


def test_it_runs_with_the_logos_taken_out(b, tmp_path, monkeypatch):
    """What NOTICE.txt promises to anyone who shares a changed version."""
    monkeypatch.setattr(server, "BRANDING", str(tmp_path / "none"))
    monkeypatch.setattr(logo, "SPLASH", str(tmp_path / "none" / "splash.png"))
    assert "Display order" in b.page("/") and screens.splash_image((128, 32)) is None


def test_every_logo_is_in_the_folder_with_the_notice():
    assert set(os.listdir(server.BRANDING)) == LOGOS | {"splash.png", "mintysoft-panel.png", "NOTICE.txt"}
    pictures = {f for d, _, fs in os.walk(os.path.join(ROOT, "rpi2dmd_plus")) for f in fs
                if f.endswith((".png", ".webp", ".svg", ".jpg")) and "branding" not in d}
    assert not pictures


def test_the_package_carries_the_licence_files():
    release = open(os.path.join(ROOT, ".github", "workflows", "release.yml")).read()
    install = open(os.path.join(ROOT, "deploy", "install.sh")).read()
    for f in ("LICENSE", "BRANDING.md", "THIRD-PARTY.md"):
        assert os.path.getsize(os.path.join(ROOT, f)) > 1000
        assert f in release and f in install, f


def test_reports_go_to_the_right_address(b):
    assert "mailto:support@mintysoft.co.uk?subject=" in b.page("/diag/report")


def test_the_about_page(b):
    p = b.page("/info")
    for words in ("<p class=n>TurboDMD Colour</p>", "<a href=https://www.mintysoft.co.uk/turbodmd-colour>www.mintysoft.co.uk/turbodmd-colour</a>", "Paul Rubens (Mfresh)<br>with a little help from Claude",
                  "/turbodmd-colour/blob/main/LICENSE>GPL-3.0 licence</a>", "/turbodmd-colour/blob/main/BRANDING.md>protected</a>", ">ACKNOWLEDGEMENTS<",
                  "<b>Henner Zeller</b> rpi-rgb-led-matrix library", "<b>CodeMan38</b> Press Start 2P", "<b>Jason Kottke</b> Silkscreen", "<b>Peter Hull</b> VT323",
                  "<a href=https://open-meteo.com/>Open-Meteo.com</a> (<a href=https://creativecommons.org/licenses/by/4.0/>licence</a>)",
                  "Football data provided by the Football-Data.org API", "<a href=mailto:support@mintysoft.co.uk>support@mintysoft.co.uk</a>",
                  "<a class=mint href=https://www.mintysoft.co.uk>", "<p class=v>Version %s</p><p class=m><a href=https://www.mintysoft.co.uk/turbodmd-colour>" % VERSION,
                  "<p class=q>For all enquiries and support contact<br><a href=mailto:", "<div class=ver>&copy; 2026 Paul Rubens (Mfresh). Names and logos are "):
        assert words in p, words
    assert "@MAIL@" not in p and "@VER@" not in p
    assert system.board_id() not in p.split("<main>")[1].split("<footer>")[0]          # the board ID is not on it (the footer is hidden)


def test_the_weather_credit(b):
    credit = "Weather data from <a href=https://open-meteo.com/>Open-Meteo.com</a> (<a href=https://creativecommons.org/licenses/by/4.0/>licence</a>)"
    b.app.settings.update({"openweather_key": ""})
    assert credit in b.page("/feeds/set?f=weather") and credit not in b.page("/feeds/set?f=news")
    b.app.settings.update({"openweather_key": "OWN-KEY"})                      # the weather is not Open-Meteo's then
    assert "Weather data from" not in b.page("/feeds/set?f=weather")


def test_save_keeps_the_position_that_is_no_longer_shown(b):
    s, W = b.app.settings, "/feeds/set?f=weather"
    s.update({"weather_place": "LEEDS", "weather_lat": "53.8", "weather_lon": "-1.5"})
    p = b.page(W)
    assert "atitude" not in p and "ongitude" not in p and "weather_lat" not in p and "53.8" not in p
    code, _, url = b.post(W, weather_place="My house", weather_text_colour="#ffffff", openweather_key="")
    assert code == 200 and url.endswith(W)
    assert (s["weather_place"], s["weather_lat"], s["weather_lon"]) == ("MY HOUSE", "53.8", "-1.5")
    b.post(W, weather_place="NEWPORT", weather_lat="51.5877", weather_lon="-2.9984")        # a tap on a place that Find found
    assert (s["weather_place"], s["weather_lat"], s["weather_lon"]) == ("NEWPORT", "51.5877", "-2.9984")
