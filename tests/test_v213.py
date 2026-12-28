"""2.13.0, the rest of the usability review: recent messages, a message for an exact time, the weather's place
by town or postcode, lists that keep still, a page for the board password, and choices kept without a Save.
Tried on a brand-new board and on a board carrying the settings file that the published 2.12.0 wrote
(tests/data/settings-saved-by-2.12.0.json). The buttons themselves are tried in a browser before a release."""
import json
import os
import re
import shutil
import time
import urllib.error

import pytest

from rpi2dmd_plus import live, messages, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web import feeds_pages
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_12_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.12.0.json")


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.12.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_12_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    app.ha.refresh_list = lambda now=False: None
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def names(page):
    return re.findall(r"<span class=tx><b>([^<]+)</b>", page)


def test_an_upgrade_keeps_everything(b):
    if b.up:
        old, s = json.load(open(SAVED_BY_2_12_0)), b.app.settings.snapshot()
        assert {k for k in old if s.get(k) != old[k]} <= {"written_by"}
        assert s["weather_place"] == "LEEDS" and s["dark_on"] is True and s["timezone"] == "Europe/Paris" and s["gif_off"] == ["Space"]
    assert b.app.recent.list() == []


# ---------------- Display a message ----------------
def send(b, text, **k):
    form = {"text": text, "as": "dmd", "font": "classic", "size": "small", "colour": "white", "hold_n": "5", "hold_unit": "minutes", "when": "now"}
    form.update(k)
    return b.post("/message/send", **form)


def test_recent_messages(b):
    assert "Recent" not in b.page("/message")
    for t in ("One", "Two <b>&", "Three", "Four", "Five", "Six"):
        send(b, t)
    send(b, "Three", colour="red", font="arcade")                                  # the same words again: to the top, not twice
    assert [i["text"] for i in b.app.recent.list()] == ["Three", "Six", "Five", "Four", "Two <b>&"]
    page = b.page("/message")
    assert ">Recent</button>" in page and "Two &lt;b&gt;&amp;" in page and "Two <b>&" not in page
    again = b.page("/message?again=0")
    assert re.search(r"<textarea[^>]*>Three</textarea>", again) and '<option value="arcade" selected>' in again
    assert messages.Recent(b.app.recent.path).list() == b.app.recent.list()          # kept over a restart
    for bad in ("9", "-1", "x", ""):
        assert re.search(r"<textarea[^>]*></textarea>", b.page("/message?again=" + bad))
    b.get("/message/forget")
    assert len(b.app.recent.list()) == 5                                            # only a press clears them, not opening an address
    b.post("/message/forget")
    assert b.app.recent.list() == [] and "Recent" not in b.page("/message")


def test_a_recent_vestaboard_message_keeps_its_look(b):
    send(b, "Dinner", **{"as": "vesta", "flap": "0", "strategy": "row", "vmin": "15"})
    page = b.page("/message?again=0")
    assert "value=vesta checked" in page and 'name=flap value=0><button type=button class="oo off">' in page and '<option value="row" selected>' in page
    assert '<option value="15" selected>15 minutes</option>' in page


def test_a_damaged_recent_file_is_ignored(tmp_path):
    p = tmp_path / "recent.json"
    for bad in ("{", '{"a": 1}', '[1, {"text": 2}, {"text": ""}]'):
        p.write_text(bad)
        assert messages.Recent(str(p)).list() == []


def test_a_message_for_an_exact_time(b):
    def due(t, day):
        n = len(b.app.scheduled.list())
        send(b, "At %s %s" % (t, day), when="at", at_t=t, at_day=day)
        items = b.app.scheduled.list()
        assert len(items) == n + 1
        it = [i for i in items if i["text"] == "At %s %s" % (t, day)][0]
        b.app.scheduled.cancel(it["id"])
        return it["at"]
    now = time.time()
    at = due("18:30", "1")
    lt, today = time.localtime(at), time.localtime(now)
    assert lt[3:5] == (18, 30) and time.localtime(at - 86400)[:3] == today[:3]
    soon, gone = time.localtime(now + 120), time.localtime(now - 120)
    assert 0 < due(time.strftime("%H:%M", soon), "0") - now <= 121                    # today; just before midnight, the next minute it is that time
    assert due(time.strftime("%H:%M", gone), "0") - now > 23 * 3600 - 300              # passed today: tomorrow, never at once
    assert 800 < due("nonsense", "0") - now < 1000                                  # no time: a quarter of an hour


def test_editing_shows_the_exact_time(b):
    send(b, "Later", when="at", at_t="18:30", at_day="1")
    it = b.app.scheduled.list()[-1]
    page = b.page("/message?edit=" + it["id"])
    assert 'name=at_t value="18:30"' in page and '<option value="1" selected>Tomorrow</option>' in page and '<option value="at" selected>' in page


# ---------------- the weather's place ----------------
def test_find_a_town_and_tap_it(b, monkeypatch):
    s = b.app.settings
    asked = []

    def get(url, headers=None, **k):
        asked.append(url)
        return json.dumps({"results": [
            {"name": "Newport", "latitude": 51.58774, "longitude": -2.99835, "country": "United Kingdom", "admin1": "Wales", "admin2": "Newport"},
            {"name": "Stratford-upon-Avon", "latitude": 52.19, "longitude": -1.70, "country": "United Kingdom", "admin1": "England"}]}).encode()
    monkeypatch.setattr(live, "http_get", get)
    page = b.page("/feeds/set?f=weather&town=Newport%2C+UK")
    assert "Newport%2C%20GB" in asked[0] and "<b>Newport</b><span>Wales, United Kingdom</span>" in page
    assert 'name=weather_lat value="51.5877"' in page and 'name=weather_place value="STRATFORD"' in page
    code, _, url = b.post("/feeds/set?f=weather", weather_place="NEWPORT", weather_lat="51.5877", weather_lon="-2.9984")
    assert code == 200 and url.endswith("/feeds/builtin") and (s["weather_place"], s["weather_lat"], s["weather_lon"]) == ("NEWPORT", "51.5877", "-2.9984")


def test_places_that_cannot_be_found(b, monkeypatch):
    monkeypatch.setattr(live, "http_get", lambda *a, **k: b'{"generationtime_ms": 0.5}')
    assert "Nothing found. Check the spelling." in b.page("/feeds/set?f=weather&town=Zzzz")

    def down(*a, **k):
        raise urllib.error.URLError("[Errno 111] refused")
    monkeypatch.setattr(live, "http_get", down)
    page = b.page("/feeds/set?f=weather&town=%3Cb%3E")
    assert ">No connection<" in page and "Errno" not in page and 'value="&lt;b&gt;"' in page


def test_a_uk_postcode(monkeypatch):
    seen = []

    def get(url, *a, **k):
        seen.append(url)
        return json.dumps({"result": {"latitude": 51.5, "longitude": -0.9, "admin_district": ["South Oxfordshire"] if "outcodes" in url else "South Oxfordshire"}}).encode()
    monkeypatch.setattr(live, "http_get", get)
    assert live.find_places("rg9") == [("South Oxfordshire", "RG9", "51.5000", "-0.9000")] and "outcodes/rg9" in seen[-1]
    assert live.find_places("RG9 1AA")[0][1] == "RG9 1AA" and "postcodes/RG91AA" in seen[-1]


@pytest.mark.parametrize("name, shown", [("Leeds", "LEEDS"), ("Zürich", "ZURICH"), ("Stratford-upon-Avon", "STRATFORD"), ("Newcastle upon Tyne", "NEWCASTLE"),
                                         ("Llanfairpwllgwyngyll", "LLANFAIRPWLL"), ("South Oxfordshire", "SOUTH")])
def test_a_place_name_fits_the_panel(name, shown):
    assert live.panel_place(name) == shown and len(shown) <= 12


# ---------------- lists ----------------
def test_readings_that_are_on_come_first_and_keep_still(b):
    s, f = b.app.settings, b.app.feed
    s.update({"feat_feed": True, "mqtt_host": "127.0.0.1"})
    for i in range(14):
        f.update("lexus.r%02d" % i, json.dumps({"label": "R%02d" % i, "text": "1", "order": i}).encode())
    url = "/feeds/readings?src=m&g=lexus"
    first = names(b.page(url))
    body = b.page(url + "&p=1")
    assert ">Previous</a>" in body and "Page 2 of" in body
    last = names(body)[-1]
    key = "i:m:lexus." + last.lower()
    was = 'name=k value="%s">' % key in body and 'class="oo on">' in body.split('name=k value="%s">' % key)[1][:200]
    b.post("/feeds/toggle", k=key, back=url + "&keep=1&p=1", on="0" if was else "1")
    assert names(b.page(url + "&keep=1&p=1"))[-1] == last and names(b.page(url + "&keep=1")) == first      # nothing moved
    assert was or names(b.page(url))[0] == last                                                        # opened again: what is on is first


def test_the_last_page_is_as_tall_as_the_others(b):
    for i in range(7):
        os.makedirs(os.path.join(b.app.media_dir, "gif", "F%d" % i))
        open(os.path.join(b.app.media_dir, "gif", "F%d" % i, "A.gif"), "wb").close()
    b.app.library.scan()
    one, two = b.page("/files/folders"), b.page("/files/folders?p=1")
    assert one.count('class="srow pad"') + one.count("<div class=srow ") == two.count('class="srow pad"') + two.count("<div class=srow ") == 5 or two.count('class="srow pad"') == 1
    assert '<span class="btn none">Previous</span>' in one and '<span class="btn none">Next</span>' in two


# ---------------- the board password, Wi-Fi settings and the time zone ----------------
def test_board_password_has_its_own_page(b):
    page = b.page("/settings/password")
    assert "<div class=title>Board password</div>" in page and ">Sign out</button>" in page and ">Change board password</button>" in page
    assert b.get("/wifi/password")[2].endswith("/settings/password") and b.get("/wifi/timezone")[2].endswith("/display/clock")
    wifi = b.page("/wifi").split("<main>")[1].split("</main>")[0]
    assert "assword" not in wifi and "zone" not in wifi
    assert b.get("/settings/password", auth=False)[0] == 401


def test_every_password_says_which_one(b):
    """No page may say only "password"."""
    for p in ("/", "/settings", "/settings/password", "/wifi", "/wifi/network", "/wifi/name", "/feeds/connection?src=m", "/feeds/connection?src=h", "/diag", "/diag/report",
              "/info", "/login?changed=1"):
        text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", b.get(p)[1], flags=re.S).replace("&#8209;", "-")
        for m in re.finditer(r"(\S*\s+)?(\S+)\s+passwords?\b(?!=)", text, re.I):
            assert re.search(r"(board|wi-fi|broker|network's)$", m.group(2), re.I), (p, m.group(0))


def test_time_zone_is_in_clock_setup(b, monkeypatch):
    monkeypatch.setattr(system, "_zones", ["Europe/London", "Europe/Paris", "Pacific/Auckland"])
    page = b.page("/display/clock")
    assert 'name="timezone"' in page and '"%s" selected' % b.app.settings["timezone"] in page
    b.post("/display/clock", timezone="Pacific/Auckland")
    assert b.app.settings["timezone"] == "Pacific/Auckland" and "Auckland" in b.page("/settings")
    b.post("/display/clock", timezone="Mars/Olympus")
    assert b.app.settings["timezone"] == "Pacific/Auckland"


# ---------------- choices kept without a Save ----------------
def test_one_choice_leaves_the_others_alone(b):
    s = b.app.settings
    for p in ("/display", "/settings/miniclock", "/settings/splash"):
        assert ">Save<" not in b.page(p), p
    b.post("/display", brightness="40")
    b.post("/display", k="dark", on="1")
    b.post("/display", dark_from="21:00")
    b.post("/display", dark_to="05:30")
    b.post("/display", brightness="50")
    assert (s["brightness"], s["dark_on"], s["dark_from"], s["dark_to"]) == (50, True, "21:00", "05:30")
    b.post("/display", k="dark", on="0")
    assert s["dark_on"] is False and s["dark_from"] == "21:00"


def test_spotify_button_words(b):
    from rpi2dmd_plus.web import home_pages
    assert "Show Spotify &ldquo;Now Playing&rdquo;" in open(home_pages.__file__).read()


def test_mintyserver_groups_on_one_page(b):
    b.app.settings.update({"feat_feed": True, "mqtt_host": "127.0.0.1", "spotify_m": False})
    for i in range(7):
        b.app.feed.update("g%d.a" % i, json.dumps({"label": "G%d" % i, "text": "1", "order": i}).encode())
    page = b.page("/feeds/source?src=m")
    assert len(names(page)) == 7 and "class=pager" not in page and 'class="stack tight"' in page
    b.app.feed.update("g7.a", json.dumps({"label": "G7", "text": "1", "order": 7}).encode())       # an eighth doesn't fit
    assert len(names(b.page("/feeds/source?src=m"))) == 6 and len(names(b.page("/feeds/source?src=m&p=1"))) == 2
