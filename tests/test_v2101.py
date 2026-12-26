"""2.10.1: ON/OFF buttons change the moment they are touched. The page says how a button should stand,
so the board ends up the way it shows however often and however quickly it is pressed. Tried on a
brand-new board and on a board carrying the settings file that the published 2.10.0 wrote
(tests/data/settings-saved-by-2.10.0.json). tabs.js itself is tried in a browser before a release. The stock market feed is gone."""
import html
import json
import os
import re
import shutil
import time

import pytest

from rpi2dmd_plus import VERSION, live, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer
from test_v26 import free_port
from test_v28 import Board

SAVED_BY_2_10_0 = os.path.join(os.path.dirname(__file__), "data", "settings-saved-by-2.10.0.json")
FORM = re.compile(r'<form method=post action="?([^">]+)"?><input type=hidden name=k value="([^"]*)">'
                  r'<input type=hidden name=back value="([^"]*)"><button class="oo (on|off)">')


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.10.0"])
def b(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media" / "gif").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_10_0, str(d / "settings.json"))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    app.library.scan()
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return Board(app, "http://127.0.0.1:%d" % port, request.param)


def buttons(b, path):
    return {html.unescape(k): (action, html.unescape(back), st) for action, k, back, st in FORM.findall(b.page(path))}


def test_an_upgrade_keeps_everything(b):
    assert VERSION == "2.10.1"
    if b.up:
        old, s = json.load(open(SAVED_BY_2_10_0)), b.app.settings
        assert {k for k in old if s.snapshot().get(k) != old[k]} <= {"written_by", "feat_stocks", "stocks_indices", "stocks_shares"}
        assert s["ha_token"] == "old.token-123" and s["ha_on"] == ["sensor.hall"] and s["football_teams"] == "LIV"


def test_every_button_ends_up_as_the_page_asked(b):
    s = b.app.settings
    s.update({"feat_feed": True, "mqtt_host": "127.0.0.1", "builtin_on": True, "football_key": "x"})
    for i in range(3):
        b.app.feed.update("lexus.r%d" % i, json.dumps({"label": "R%d" % i, "text": "1"}).encode())
    seen = set()
    for path in ("/feeds/builtin", "/feeds/connection?src=h", "/feeds/source?src=m", "/feeds/readings?src=m&g=lexus", "/mintyserver",
                 "/settings/miniclock", "/settings/splash"):
        for key, (action, back, st) in buttons(b, path).items():
            seen.add(key)
            first, other = ("0", "1") if st == "on" else ("1", "0")
            for want in (first, first, other, other, first, other):            # a press that arrives twice changes nothing
                code, _, _ = b.post(action, k=key, back=back, on=want)
                assert code == 200
                assert buttons(b, path)[key][2] == ("on" if want == "1" else "off"), (key, want)
            b.post(action, k=key, back=back)                                    # a page from before 2.10.1 only says "change"
            assert buttons(b, path)[key][2] == ("off" if st == "on" else "on"), key
            b.post(action, k=key, back=back)
    assert {"builtin", "b:weather", "ha", "g:m:lexus", "i:m:lexus.r0", "mintyserver", "clock", "splash"} <= seen, seen


def test_home_assistant_buttons(b):
    s, f = b.app.settings, b.app.feed
    s.update({"use_ha": True, "ha_linked": True, "ha_url": "http://127.0.0.1:1", "ha_token": "x", "ha_on": ["sensor.hall"], "feed_groups_off": []})
    p = {"id": "sensor.hall", "key": "h:sensor.hall", "group": "h:temperature", "src": "h", "label": "HALL", "full": "Hall", "text": "20", "order": 0}
    f.pieces["h:sensor.hall"] = dict(p, at=time.time(), stale=0)
    back = "/feeds/source?src=h"
    for want in "0011010":
        b.post("/feeds/toggle", k="g:h:temperature", back=back, on=want)
        assert ("h:temperature" in s["feed_groups_off"]) == (want == "0")
    for want in "0010011":
        b.post("/feeds/toggle", k="i:h:sensor.hall", back=back, on=want)
        assert ("sensor.hall" in s["ha_on"]) == (want == "1")
    b.post("/feeds/toggle", k="i:h:sensor.hall", back=back, on="0")
    _, _, url = b.post("/feeds/toggle", k="g:h:temperature", back=back, on="1")       # nothing chosen: its own page opens
    assert "/feeds/readings?src=h&g=temperature" in url
    _, _, url = b.post("/feeds/toggle", k="g:h:temperature", back=back, on="0")
    assert url.endswith(back)


def test_the_stock_market_is_gone(b):
    s, L = b.app.settings, b.app.live
    if b.up:
        assert json.load(open(SAVED_BY_2_10_0))["feat_stocks"] is True
    assert not [k for k in s.snapshot() if "stocks" in k] and "stocks" not in L.PAGES
    s.update({"feat_weather": True})                                       # saving goes on as before
    assert not [k for k in json.load(open(s.path)) if "stocks" in k]
    body = b.page("/feeds/builtin")
    assert "Stock market" not in body and "Football" in body
    b.page("/feeds/set?f=stocks")                                          # an old link leads back to the list
    b.post("/feeds/toggle", k="b:stocks", back="/feeds/builtin", on="1")
    for p in ("/", "/feeds", "/diag", "/diag.txt", "/display/order"):
        b.page(p)


def test_the_news_has_no_counter(b):
    b.app.live.data["news"] = ["HEADLINE %d" % i for i in range(10)]
    scr = screens.NewsScreen(b.app, "news", 8000)
    top = scr.frame(0).crop((0, 0, 128, 10))                               # the headline itself runs below
    word = screens.fonts and screens.text_width("NEWS", 1)
    assert top.crop((0, 0, word, 10)).getbbox() and not top.crop((word + 1, 0, 128, 10)).getbbox()


def test_figures_2_10_0_kept_are_ignored(tmp_path):
    p = tmp_path / "feeds-cache.json"
    p.write_text(json.dumps({"data": {"stocks": {"^FTSE": {"level": 1}}, "news": ["A"]}, "calls": {"stocks": ["2026-12-26", 4]}, "last": {"stocks": 5, "news": 6}}))
    L = live.Live({}, None, str(p))
    assert L.data == {"news": ["A"]} and "stocks" not in L.calls and "stocks" not in L.last


def test_the_name_beside_the_mini_clock(b, monkeypatch):
    """With 10:04AM on the top row, LEXUS BATTERY was shown as LEXU: the sender's four-letter form."""
    f = b.app.feed
    b.app.settings.update({"feat_feed": True, "feed_learn_until": 0})
    for i, (label, text) in enumerate((("LEXUS BATTERY", "96%"), ("LEXUS RANGE", "304MI"), ("LEXUS ODOMETER", "304MI"))):
        f.update("lexus.t%d" % i, json.dumps({"label": label, "short": "LEXU", "text": text, "order": i}).encode())
    ps = [p for p in f.list() if p["id"].startswith("lexus.t")]
    monkeypatch.setattr(f, "shown", lambda: ps)
    sc = screens.FeedScreen(b.app, "feed", 5000)
    clock = 28                                                                 # lights that a small 10:04AM takes
    names = [sc.row_text(p, clock) for p in ps]
    assert names == [("LEXUS BATTERY", "96%"), ("LEXUS RANGE", "304MI"), ("LEXUS ODOME", "304MI")]
    for name, text in names:
        assert len(name) * 6 - 1 + 2 + len(text) * 6 - 1 + clock <= 128
    for label in ("LEXUS BATTERY", "POWERWALL", "LIVING ROOM TEMP"):
        for room in range(20):
            assert len(screens.fit_name(label, label[:4], room)) <= room
    assert screens.fit_name("LEXUS BATTERY", "LEXU", 8) == "LEXUS" and screens.fit_name("LEXUS BATTERY", "LEX", 4) == "LEX"


def test_spotify_shows_only_by_its_button(b):
    s, f = b.app.settings, b.app.feed
    s.update({"feat_feed": True, "mqtt_host": "broker", "feed_items_off": [], "feed_groups_off": [], "ha_on": []})

    def put(i, **d):
        f.update(i, json.dumps(dict({"ts": int(time.time()), "stale_after_s": 120}, **d)).encode())
    put("spotify.playing", label="PLAYING", text="PLAYING", value=1, order=1)
    put("spotify.track", label="TRACK", text="BLUE MONDAY", order=2)
    s.update({"feed_items_off": []})
    assert f.shown() == [] and f.groups("m") == [] and f.on_of("m") == (0, 0) and f.chosen() == 0
    assert b.app.engine._start_step("minty", 10, time.time()) is None                  # playing, but nothing to show as a feed
    put("lexus.battery", label="LEXUS BATTERY", text="96%", order=300)
    s.update({"feed_items_off": []})
    assert [p["id"] for p in f.shown()] == ["lexus.battery"] and f.on_of("m") == (1, 1)
    assert not any("spotify" in k for k in s["feed_items_seen"])
    body = b.page("/feeds/source?src=m")
    assert "Button on Home" in body and "g=spotify" not in body
    assert s["spotify_m"] is True and s["spotify_h"] is (b.up or False)                # an upgraded board keeps the button it had
    for _ in range(2):
        b.post("/feeds/toggle", k="s:m", back="/feeds/source?src=m", on="0")
    assert s["spotify_m"] is False and "Spotify now playing" not in b.page("/") and "No button on Home" in b.page("/feeds/source?src=m")
    b.post("/feeds/toggle", k="s:m", back="/feeds/source?src=m", on="1")
    assert "Show Spotify now playing" in b.page("/") and b.app.playing.state()["track"] == "BLUE MONDAY"
    b.post("/playing", a="show")
    assert b.app.engine.playing and "Stop Spotify now playing" in b.page("/")
    b.post("/playing", a="stop")
    assert not b.app.engine.playing and "Show Spotify now playing" in b.page("/")
