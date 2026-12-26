"""2.10.1: ON/OFF buttons change the moment they are touched. The page says how a button should stand,
so the board ends up the way it shows however often and however quickly it is pressed. Tried on a
brand-new board and on a board carrying the settings file that the published 2.10.0 wrote
(tests/data/settings-saved-by-2.10.0.json). tabs.js itself is tried in a browser before a release. Also: an index that did not answer is asked again soon."""
import html
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse

import pytest

from rpi2dmd_plus import VERSION, live, screens, stocks, system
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
        assert {k for k in old if s[k] != old[k]} <= {"written_by"}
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
    assert {"builtin", "b:weather", "b:stocks", "ha", "g:m:lexus", "i:m:lexus.r0", "mintyserver", "clock", "splash"} <= seen, seen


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


def yahoo(level, start, end):
    return json.dumps({"chart": {"result": [{"meta": {"regularMarketPrice": level, "chartPreviousClose": level, "currentTradingPeriod": {
        "regular": {"start": start, "end": end}}}}]}}).encode()


def test_only_the_ftse_answered_on_a_saturday(b, monkeypatch):
    """What an owner saw with 2.10.0: the first index answered and the rest didn't, and they were left for six hours."""
    s, L = b.app.settings, b.app.live
    now, asked, answer = time.time(), [], {}
    monkeypatch.setattr(stocks, "PAUSE_S", 0)
    shut = now - 20 * 3600                                    # yesterday's hours: every market is closed
    monkeypatch.setattr(stocks, "_next_open", lambda start, t: start + 3 * 86400 if t >= start else start)

    def get(url, headers=None, timeout=12, redirect=True):
        code = urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])
        asked.append(code)
        if isinstance(answer.get(code), Exception):
            raise answer[code]
        return yahoo(9000, shut - 30600, shut)
    monkeypatch.setattr(live, "http_get", get)
    for c in ("^FTMC", "^IXIC", "^DJI"):
        answer[c] = urllib.error.HTTPError("u", 429, "slow", {}, None)
    s.update({"feat_stocks": True, "builtin_on": True})
    assert L.poll("stocks", now) and asked == ["^FTSE", "^FTMC"]
    assert [x[0] for x in L.stock_lines()] == ["FTSE"] and L.next["stocks"] == pytest.approx(now + stocks.REFUSED_S)
    assert '<span class="st-bad">FTSE250, NASDAQ, DOW not available</span>' in b.page("/feeds/builtin")
    # the next round asks only for the missing ones, and once they answer nothing more until a market opens
    asked.clear()
    answer.clear()
    assert L.poll("stocks", now + 1800) and asked == ["^FTMC", "^IXIC", "^DJI"]
    assert [x[0] for x in L.stock_lines()] == ["FTSE", "FTSE250", "NASDAQ", "DOW"]
    assert "not available" not in b.page("/feeds/builtin") and L.next["stocks"] > now + 86400
    # one that never answers: every quarter of an hour, then every six hours, and the others are left in peace
    answer["^DJI"] = OSError("down")
    L.data["stocks"]["^DJI"] = {}
    asked.clear()
    for i in range(5):
        t = now + 3600 + i * 900
        L.poll("stocks", t)
        assert L.next["stocks"] == pytest.approx(t + (stocks.EVERY_S if i < 3 else stocks.SLOW_S)), i
    assert set(asked) == {"^DJI"} and len(L.stock_lines()) == 3
    assert "DOW not available" in b.page("/feeds/builtin")


def test_the_cache_2_10_0_left_behind(b):
    """Its figures carry no time of asking: every index is due, the unanswered ones first."""
    now = time.time()
    data = {"^FTSE": {"level": 1.0, "pct": 0, "open": now - 90000, "close": now - 60000}, "^FTMC": {"bad": now}}
    assert stocks.to_ask(["^FTSE", "^FTMC", "^IXIC"], data, now) == ["^FTMC", "^IXIC", "^FTSE"]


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


def test_the_stock_market_is_a_ticker(b, monkeypatch):
    L = b.app.live
    rows = [(n, "10938 +0.3%", 1, False) for n in ("FTSE", "FTSE250", "NASDAQ", "DOW")]
    monkeypatch.setattr(L, "stock_lines", lambda now=None: rows)
    sc = screens.StocksScreen(b.app, "stocks", 30000)
    assert sc.frame(0).getbbox() is None and sc.speed == 60                          # it comes in from the right
    left = [sc.frame(ms).getbbox()[0] for ms in (300, 600, 900, 1200)]
    assert left == sorted(left, reverse=True) and left[0] > 100
    assert all(sc.frame(ms).getbbox() for ms in range(1000, 60000, 500))              # round and round, never blank
    assert L.ticker_next == 0
    # a short turn goes faster, and the next turn carries on where it stopped: all four are seen
    seen = []
    for _ in range(4):
        sc = screens.StocksScreen(b.app, "stocks", 5000)
        assert sc.speed == 90
        seen.append(sc.rows[0][0].strip())
    assert seen == ["FTSE", "FTSE250", "NASDAQ", "DOW"]
    monkeypatch.setattr(L, "stock_lines", lambda now=None: [])
    assert screens.StocksScreen(b.app, "stocks", 5000).frame(900).getbbox() is None


def test_no_spotify_readings_unless_music_plays(b):
    s, f = b.app.settings, b.app.feed
    s.update({"feat_feed": True, "feed_items_off": [], "feed_groups_off": [], "ha_on": []})
    now = int(time.time())

    def put(i, **d):
        f.update(i, json.dumps(dict({"ts": now, "stale_after_s": 120}, **d)).encode())

    def play(word, value):
        put("spotify.playing", label="PLAYING", text=word, value=value, order=902)
        s.update({"feed_items_off": []})
        return [p["id"] for p in f.shown()]
    put("lexus.battery", label="LEXUS BATTERY", text="96%", order=300)
    put("spotify.track", label="TRACK", text="BLUE MONDAY", order=900)
    put("spotify.art", label="ALBUM PICTURE", text="--", order=904)
    assert play("PLAYING", 1) == ["lexus.battery", "spotify.track", "spotify.playing"]
    assert play("PAUSED", 0) == ["lexus.battery"] and play("STOPPED", 0) == ["lexus.battery"]
    assert "spotify" in str(f.groups("m")).lower() and f.chosen() == 4                # still listed on the pages
    s.update({"feed_items_off": ["m:lexus.battery"]})
    assert f.shown() == [] and b.app.engine._start_step("minty", 10, time.time()) is None      # nothing left: the step is passed over
    s.update({"feed_items_off": []})
    play("PLAYING", 1)
    f.server = "offline"
    assert [p["id"] for p in f.shown()] == ["lexus.battery"]
