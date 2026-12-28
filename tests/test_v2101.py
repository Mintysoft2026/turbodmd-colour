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

from rpi2dmd_plus import football, live, screens, system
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
    if b.up:
        old, s = json.load(open(SAVED_BY_2_10_0)), b.app.settings
        assert {k for k in old if s.snapshot().get(k) != old[k]} <= {"written_by", "feat_stocks", "stocks_indices", "stocks_shares",
                                                                         "football_teams", "football_comps", "football_only", "football_goals"}
        assert s["ha_token"] == "old.token-123" and s["ha_on"] == ["sensor.hall"] and s["football_key"] == "old-football-key" and s["feat_football"] is True and s["football_on"] is False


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
    assert s["spotify_m"] is False and "Spotify &ldquo;Now Playing&rdquo;" not in b.page("/") and "No button on Home" in b.page("/feeds/source?src=m")
    b.post("/feeds/toggle", k="s:m", back="/feeds/source?src=m", on="1")
    assert "Show Spotify &ldquo;Now Playing&rdquo;" in b.page("/") and b.app.playing.state()["track"] == "BLUE MONDAY"
    b.post("/playing", a="show")
    assert b.app.engine.playing and "Stop Spotify &ldquo;Now Playing&rdquo;" in b.page("/")
    b.post("/playing", a="stop")
    assert not b.app.engine.playing and "Show Spotify &ldquo;Now Playing&rdquo;" in b.page("/")


# ---------------- football, as Mintyserver shows it ----------------
def fd(i, h, a, hs, as_, status, ko, comp="PL"):
    return {"id": i, "status": status, "utcDate": time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(ko)), "competition": {"code": comp},
            "homeTeam": {"id": i * 10, "tla": h, "name": h}, "awayTeam": {"id": i * 10 + 1, "tla": a, "name": a},
            "score": {"fullTime": {"home": hs, "away": as_}}}


NAMES = ["ARS", "BOU", "BHA", "EVE", "CHE", "AVL", "LIV", "NEW", "SUN", "NOT"]


@pytest.fixture
def fb(b, monkeypatch):
    """Football switched on, with a reply the test can change. fb.ask(t) reads the scores as if at time t."""
    class F:
        now, urls, matches = time.time(), [], []

        def ask(self, t):
            b.app.live.last["football"] = 0
            with monkeypatch.context() as m:
                m.setattr(live.time, "time", lambda: t)
                assert b.app.live.poll("football", t)

        def panel(self, t=None):
            ms, dimmed = b.app.live.football_panel(self.now if t is None else t)
            return ["%s %d-%d %s %s" % (m["h"], m["hs"], m["as"], m["a"], m["state"]) for m in ms], dimmed

    f = F()

    def get(url, headers=None, **k):
        F.urls.append(url)
        assert headers == {"X-Auth-Token": "KEY1"} and "KEY1" not in url
        if f.matches is None:
            raise OSError("down")
        return json.dumps({"matches": f.matches}).encode()
    monkeypatch.setattr(live, "http_get", get)
    b.app.settings.update({"builtin_on": True, "football_key": "KEY1", "feat_football": True, "football_on": True})
    b.app.live.data.pop("football", None)
    return f


def test_the_football_button(b):
    s = b.app.settings
    s.update({"football_key": "", "feat_football": False})
    assert "football scores" not in b.page("/") and "Needs a football-data.org key" in b.page("/feeds/builtin")
    b.post("/feeds/set?f=football", football_key="KEY1")
    body = b.page("/feeds/set?f=football")
    assert s["football_key"] == "KEY1" and "<select" not in body and "Teams to follow" not in body and "KEY1" not in body
    assert "football scores" not in b.page("/")                                       # not switched on in Built-in feeds
    b.post("/football", on="1")
    assert s["football_on"] is False
    b.post("/feeds/toggle", k="b:football", back="/feeds/builtin", on="1")
    assert "Show football scores" in b.page("/") and "Button on Home" in b.page("/feeds/builtin")
    for _ in range(2):
        b.post("/football", on="1")
    assert s["football_on"] is True and "Stop football scores" in b.page("/") and json.loads(b.page("/api/playing"))["fb"] == "on"
    s.update({"builtin_on": False})
    assert "football scores" not in b.page("/") and not b.app.live.football_on()
    s.update({"builtin_on": True})
    b.post("/football", on="0")
    assert s["football_on"] is False and "Show football scores" in b.page("/")


def test_every_match_being_played_three_at_a_time(b, fb):
    t = fb.now
    fb.matches = [fd(9 - i, NAMES[2 * i], NAMES[2 * i + 1], i, 0, "PAUSED" if i == 1 else "IN_PLAY", t - 1800 + 60 * i) for i in range(5)]
    fb.matches += [fd(20, "FUL", "TOT", 0, 0, "TIMED", t + 7200), fd(21, "RMA", "BAR", 1, 1, "IN_PLAY", t - 600, "PD")]
    fb.ask(t)
    assert "competitions=PL" in fb.urls[0] and b.app.live.next["football"] == pytest.approx(t + 100)
    assert fb.panel() == (["ARS 0-0 BOU live", "BHA 1-0 EVE ht", "CHE 2-0 AVL live", "LIV 3-0 NEW live", "SUN 4-0 NOT live"], False)
    sc = b.app.engine._owner(t)[0]
    assert isinstance(sc, screens.FootballScreen) and isinstance(sc, screens.InfoScreen)          # so the mini clock is on it
    one, two, again = sc.frame(0), sc.frame(10000), sc.frame(20000)
    assert one.tobytes() == sc.frame(9999).tobytes() == again.tobytes() != two.tobytes()
    assert one.getpixel((0, 4)) == (255, 0, 0) and football.team_colour("CHE") in [one.getpixel((x, 26)) for x in range(18)]
    assert not two.crop((0, 22, 128, 32)).getbbox() and two.crop((0, 0, 18, 10)).getbbox()        # two matches: the bottom row is empty
    assert not b.app.live.available("football") and "football" not in [p for p in b.app.info_pages() if b.app.info_available(p)]
    b.app.engine.show_football(False)
    assert fb.panel() == ([], False) and not isinstance(b.app.engine._owner(t)[0], screens.FootballScreen)


def test_goals_and_red_cards(b, fb):
    t, e = fb.now, b.app.engine
    fb.matches = [fd(1, "ARS", "CHE", 0, 0, "IN_PLAY", t - 1800), fd(2, "EVE", "NEW", 1, 0, "IN_PLAY", t - 1700)]
    fb.ask(t)
    assert not e.goals
    fb.matches = [fd(1, "ARS", "CHE", 1, 1, "IN_PLAY", t - 1800), dict(fd(2, "EVE", "NEW", 0, 0, "IN_PLAY", t - 1700), bookings=[{"card": "RED_CARD", "team": {"id": 21}}])]
    fb.ask(t + 100)
    assert [(g.name, g.m["h"], g.side) for g in e.goals] == [("goal", "ARS", "h"), ("goal", "ARS", "a"), ("red card", "EVE", "a")]     # one ruled out: no screen
    first = e._owner(t + 100)[0]
    assert first.name == "goal" and e._owner(t + 129)[0] is first and e._owner(t + 131)[0] is not first and e._owner(t + 131)[0].name == "goal"
    screens.CORNER[:] = screens.corner_size(b.app)
    red = e.goals[0].frame(0)
    assert not red.crop((128 - screens.CORNER[0], 0, 128, screens.CORNER[1])).getbbox()          # clear of the mini clock
    screens.CORNER[:] = [0, 0]
    e._owner(t + 162), e._owner(t + 193)
    assert isinstance(e._owner(t + 193)[0], screens.FootballScreen)
    # a message is not interrupted, and the scores come back after it
    e.show_message([[1] * 15 for _ in range(3)])
    fb.matches[0]["score"]["fullTime"]["home"] = 2
    fb.ask(t + 200)
    assert not e.goals and not isinstance(e._owner(t + 200)[0], screens.FootballScreen)
    e.exit_note()
    assert isinstance(e._owner(t + 201)[0], screens.FootballScreen)
    # nor is Spotify
    e.playing = {"mode": "time", "until": t + 9999}
    b.app.playing.state, b.app.playing.available = lambda now=None: {"playing": True}, lambda: True
    fb.matches[0]["score"]["fullTime"]["home"] = 3
    fb.ask(t + 300)
    assert not e.goals


def test_final_results_then_back_to_normal(b, fb):
    t = fb.now = time.mktime(time.localtime()[:3] + (16, 0, 0, 0, 0, -1))        # an afternoon: "today's results" are one day's
    assert fb.panel() == ([], False)                                                                 # no match on: nothing from football
    fb.matches = [fd(1, "ARS", "CHE", 2, 1, "IN_PLAY", t - 6000), fd(2, "EVE", "NEW", 1, 0, "IN_PLAY", t - 5900)]
    fb.ask(t)
    fb.matches = [fd(1, "ARS", "CHE", 2, 1, "FINISHED", t - 6000), fd(2, "EVE", "NEW", 1, 0, "IN_PLAY", t - 5900)]
    fb.ask(t + 100)
    assert fb.panel(t + 100)[0] == ["EVE 1-0 NEW live"]
    fb.matches[1]["status"] = "FINISHED"
    fb.ask(t + 200)
    assert fb.panel(t + 1900) == (["ARS 2-1 CHE ft", "EVE 1-0 NEW ft"], False) and fb.panel(t + 2001) == ([], False)
    again = live.Live(b.app.settings, None, b.app.live.cache_path)                                   # a restart keeps them up
    assert len(again.football_panel(t + 300)[0]) == 2
    fb.matches.append(fd(3, "LIV", "HUL", 0, 0, "IN_PLAY", t + 200))
    fb.ask(t + 300)
    assert fb.panel(t + 300)[0] == ["LIV 0-0 HUL live"]


def test_scores_that_stop_arriving(b, fb):
    t = fb.now
    fb.matches = [fd(1, "ARS", "CHE", 0, 0, "IN_PLAY", t - 1800)]
    fb.ask(t)
    fb.matches = None
    fb.ask(t + 100)
    assert fb.panel(t + 599)[1] is False and fb.panel(t + 601) == (["ARS 0-0 CHE live"], True) and fb.panel(t + 1801) == ([], False)


def test_nothing_is_asked_while_the_button_is_off(b, fb):
    b.app.settings.update({"football_on": False, "feat_weather": False, "feat_news": False})
    b.app.live.start()
    time.sleep(0.4)
    assert not fb.urls
    b.app.engine.show_football(True)
    time.sleep(0.4)
    b.app.live.stop()
    assert len(fb.urls) == 1


def test_team_colours():
    assert football.team_colour("XYZ") == (255, 255, 255)
    assert football.team_colour("WHU") == football.team_colour("BUR") == football.team_colour("AVL")      # clubs that could come up
    assert all(max(c) >= 200 for c in football.TEAMS.values())                                             # none too dark for the panel
    assert football.team_colour("LIV") == football.team_colour("ARS") and football.team_colour("EVE") == football.team_colour("CHE")
