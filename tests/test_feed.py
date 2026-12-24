"""The data feed (shared-contract.md v0.3, section 3): pieces over MQTT shown with the other feeds."""
import json
import time

import pytest

from rpi2dmd_plus import feed, gfx, screens, system
from rpi2dmd_plus.app import App

PREFIX = "mintyserver/feed/turbodmd_colour"
EXAMPLE = {"id": "lexus.battery", "label": "LEXUS BATTERY", "short": "LEX", "text": "67%", "value": 67, "unit": "%",
           "level": "ok", "order": 10, "min": 0, "max": 100, "ts": 1797540000, "stale_after_s": 28800}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    a = App(str(tmp_path / "state"), str(tmp_path / "media"), simulate=True)
    a.settings.update({"feat_feed": True, "feat_mqtt": True})
    return a


def send(app, item, piece, prefix=PREFIX):
    body = piece if isinstance(piece, bytes) else json.dumps(piece).encode()
    return app.feed.message("%s/%s" % (prefix, item), body, PREFIX)


def piece(**kw):
    d = dict(EXAMPLE, ts=time.time())
    d.update(kw)
    return d


def test_contract_example_is_taken(app):
    assert len(json.dumps(EXAMPLE)) <= feed.MAX_BYTES
    assert send(app, "lexus.battery", EXAMPLE)
    (p,) = app.feed.list()
    assert (p["label"], p["short"], p["text"], p["level"], p["order"]) == ("LEXUS BATTERY", "LEX", "67%", "ok", 10)
    assert p["ts"] == 1797540000 and p["stale_after_s"] == 28800


def test_other_topics_are_not_the_feed(app):
    assert not app.feed.message("somewhere/else", b"{}", PREFIX)
    assert send(app, "a/b", piece()) and app.feed.count() == 0          # an item id has no "/"
    assert not send(app, "x", piece(), prefix="mintyserver/feed/turbodmd") and app.feed.count() == 0


def test_empty_message_removes_the_piece(app):
    send(app, "a", piece())
    send(app, "b", piece())
    send(app, "a", b"")
    assert [p["id"] for p in app.feed.list()] == ["b"]


def test_order_lowest_first(app):
    send(app, "z", piece(order=1))
    send(app, "a", piece(order=30))
    send(app, "m", piece(order=2))
    send(app, "n", {"text": "X"})                                       # no order: last
    assert [p["id"] for p in app.feed.list()] == ["z", "m", "a", "n"]


def test_at_most_24_pieces_but_updates_still_arrive(app):
    for i in range(70):
        send(app, "p%02d" % i, piece(order=i))
    assert app.feed.count() == feed.MAX_PIECES == 60
    send(app, "p03", piece(order=3, text="NEW"))
    assert [p for p in app.feed.list() if p["id"] == "p03"][0]["text"] == "NEW"


def test_too_big_and_rubbish_are_ignored(app):
    send(app, "big", piece(label="X" * 400))
    send(app, "bad", b"not json")
    send(app, "list", b"[1,2]")
    assert app.feed.count() == 0 and app.feed.ignored == 3


def test_text_is_limited_and_other_characters_are_blank(app):
    send(app, "t", piece(text="12°c outside and far too long", label="living room temperature", short="LIVING"))
    (p,) = app.feed.list()
    assert p["text"] == "12 C OUTSIDE AN" and p["label"] == "LIVING ROOM TEM" and p["short"] == "LIVI"
    send(app, "u", {"text": None, "value": None})
    assert [q for q in app.feed.list() if q["id"] == "u"][0]["text"] == "--"


def test_stale_comes_from_the_piece_only(app):
    now = time.time()
    send(app, "old", piece(ts=now - 7 * 3600, stale_after_s=28800))      # 7 hours old, limit 8: fresh
    send(app, "older", piece(ts=now - 9 * 3600, stale_after_s=28800))    # 9 hours old: stale
    send(app, "nolimit", {"text": "1", "ts": now - 10 ** 7})             # no limit given: never stale
    st = {p["id"]: app.feed.stale(p) for p in app.feed.list()}
    assert st == {"old": False, "older": True, "nolimit": False}


def test_no_stale_mark_until_the_board_has_the_time(app, monkeypatch):
    send(app, "older", piece(ts=time.time() - 9 * 3600))
    monkeypatch.setattr(system, "clock_synced", lambda: False)
    assert not app.feed.stale(app.feed.list()[0])


def test_mintyserver_status(app):
    send(app, "a", piece())
    p = app.feed.list()[0]
    assert app.feed.server is None and not app.feed.stale(p)             # never published: ignored
    app.feed.message("mintyserver/status", b"offline", PREFIX)
    assert app.feed.stale(p)
    app.feed.message("mintyserver/status", b"online", PREFIX)
    assert not app.feed.stale(p)


def test_pieces_are_a_live_info_page_not_a_message(app):
    assert not app.info_available("feed") and "feed" in app.info_pages()
    board = [list(r) for r in app.engine.board]
    send(app, "a", piece())
    assert app.info_available("feed")
    assert not app.engine.note_mode and app.engine.board == board         # never a message, no hold time
    assert app.engine.show_info_now()
    assert isinstance(app.engine.info, screens.FeedScreen)
    app.settings.update({"feat_feed": False})
    assert not app.info_available("feed")


def lit(img, box):
    """The set of colours (not black) inside a box."""
    return {c for _, c in img.crop(box).getcolors(4096) if c != (0, 0, 0)}


def test_page_layout_colours_and_dimmer_when_stale(app):
    app.settings.update({"info_colours": "follow", "colour_mode": "one", "colour": "#0000ff"})
    now = time.time()
    send(app, "a", piece(order=1, label="LEXUS BATTERY", text="67%", level="ok", value=None))
    send(app, "b", piece(order=2, label="POWERWALL", text="12%", level="alert", value=None))
    send(app, "c", piece(order=3, label="FIAT BATTERY", text="40%", level="warn", ts=now - 9 * 3600, value=None))
    send(app, "d", piece(order=4, label="OUTSIDE", text="4C", level="", value=None))
    sc = screens.FeedScreen(app, "feed", 5000)
    assert sc.pages == 2 and sc.length_ms == 10000 and sc.name == "data feed"
    img = sc.frame(0)
    W = app.size[0]
    right = lambda row: lit(img, (W - 20, 1 + row * 11, W, 8 + row * 11))
    assert right(0) == {gfx.GREEN} and right(1) == {gfx.RED}
    assert right(2) == {gfx.dim(gfx.AMBER, sc.STALE_DIM)}                # stale: same colour, dimmer
    assert lit(img, (0, 1, 60, 8)) == {gfx.dim((0, 0, 255), 0.6)}        # the name, in the heading colour
    assert lit(sc.frame(5000), (W - 12, 0, W, 32)) == {(0, 0, 255)}      # page 2: no level = the usual colour


def test_bar_under_a_piece_with_a_range(app):
    f = screens.FeedScreen.bar_fraction
    base = {"value": 67, "unit": "%", "min": None, "max": None}
    assert f(base) == 0.67                                               # % means 0 to 100
    assert f(dict(base, unit="KW")) is None                              # no range: no bar
    assert f(dict(base, unit="KW", min=0, max=134)) == 0.5
    assert f(dict(base, value=None)) is None and f(dict(base, min=5, max=5)) is None
    assert f(dict(base, value=250)) == 1.0 and f(dict(base, value=-3)) == 0.0
    app.settings.update({"info_colours": "follow", "colour_mode": "one", "colour": "#0000ff"})
    send(app, "a", piece(order=1, text="50%", value=50, level="ok"))
    send(app, "b", piece(order=2, text="4C", value=4, unit="C", min=None, max=None, level="ok"))
    send(app, "c", piece(order=3, text="25%", value=25, level="alert", ts=time.time() - 9 * 3600))
    sc = screens.FeedScreen(app, "feed", 5000)
    img = sc.frame(0)
    W, H = app.size
    back = gfx.dim(gfx.GREEN, sc.BAR_BACK)
    assert lit(img, (0, 8, W // 2, 10)) == {gfx.GREEN} and lit(img, (W // 2, 8, W, 10)) == {back}
    assert lit(img, (0, 19, W, 21)) == set()                             # no range: no bar
    red = gfx.dim(gfx.RED, sc.STALE_DIM)                                 # stale: the bar is dimmer too
    assert lit(img, (0, 30, W // 4, 32)) == {red} and lit(img, (W // 4, 30, W, 32)) == {gfx.dim(red, sc.BAR_BACK)}
    assert lit(img, (W - 17, 22, W, 29)) == {red}                        # all three rows and bars fit on the panel


def test_short_name_when_the_label_will_not_fit(app):
    send(app, "a", piece(label="LEXUS BATTERY", short="LEX", text="67% AT HOME NOW"))
    sc = screens.FeedScreen(app, "feed", 5000)
    assert sc.row_text(sc.pieces[0]) == ("LEX", "67% AT HOME NOW")
    send(app, "a", piece(label="LEXUS BATTERY", short="LEX", text="67%"))
    sc = screens.FeedScreen(app, "feed", 5000)
    assert sc.row_text(sc.pieces[0]) == ("LEXUS BATTERY", "67%")


class FakeClient:
    def __init__(self):
        self.sent, self.subs = {}, []

    def publish(self, topic, payload, retain=False, **kw):
        self.sent[topic] = (payload, retain)

    def subscribe(self, topic, *a, **kw):
        self.subs.append(topic)


class Msg:
    def __init__(self, topic, payload):
        self.topic, self.payload = topic, payload


def test_mqtt_subscribes_and_says_what_it_can_do(app):
    c = FakeClient()
    app.mqtt._on_connect(c, None, None, 0)
    assert PREFIX + "/+" in c.subs and "mintyserver/status" in c.subs
    body, retained = c.sent[app.mqtt.base + "/capabilities"]
    caps = json.loads(body)
    assert retained and caps["product"] == "turbodmd-colour" and caps["feed"] == 1 and caps["feed_on"] is True
    assert caps["max_pieces"] == 60 and caps["bars"] is True and caps["colours"] == "rgb" and caps["cols"] == 15 and caps["rows"] == 3
    app.mqtt._on_message(c, None, Msg(PREFIX + "/lexus.battery", json.dumps(piece()).encode()))
    assert app.feed.count() == 1
    app.mqtt._on_message(c, None, Msg(app.mqtt.base + "/message/set", b"HELLO"))     # the remote control still works
    assert app.engine.note_mode and app.feed.count() == 1


def test_feed_off_means_no_subscription(app):
    app.settings.update({"feat_feed": False})
    c = FakeClient()
    app.mqtt._on_connect(c, None, None, 0)
    assert not [t for t in c.subs if t.startswith("mintyserver/")]
    assert json.loads(c.sent[app.mqtt.base + "/capabilities"][0])["feed_on"] is False
    app.mqtt._on_message(c, None, Msg(PREFIX + "/x", json.dumps(piece()).encode()))
    assert app.feed.count() == 0


def test_feed_topic_setting(app):
    assert feed.clean_prefix(" home/feed/kitchen/ ") == "home/feed/kitchen"
    assert feed.clean_prefix("mintyserver/#") == "" and feed.clean_prefix("a/+/b") == "" and feed.clean_prefix("") == ""
    app.settings.update({"feed_prefix": "home/pieces"})
    assert app.mqtt.feed_prefix() == "home/pieces" and app.mqtt._wanted()[5] == "home/pieces"
    assert "home/pieces" in app.feed.status()


# ---------------- 2.2.0: the Feeds pages ----------------
def test_every_switched_on_feed_is_shown_each_time(app):
    """Not one feed per turn: when the feeds are due they all run, one after another."""
    app.live.data["news"] = ["HEADLINE ONE"]
    app.settings.update({"feat_news": True, "feat_countdown": True, "countdown_date": "2099-01-01", "info_every_min": 1})
    send(app, "lexus.battery", piece())
    eng = app.engine
    eng.last_info_end = time.time() - 120
    seen = []
    eng.info_queue = [p for p in app.info_pages() if app.info_available(p)]
    assert eng.info_queue == ["news", "countdown", "feed"]
    eng.show_info_now()
    while eng.info:
        seen.append(eng.info.name)
        eng.info = None
        eng._next_info()
    assert seen == ["news", "countdown", "data feed"]


def test_home_assistant_readings_use_their_own_topic(app):
    app.settings.update({"use_ha": True})

    class Msg:
        def __init__(self, topic, payload):
            self.topic, self.payload = topic, payload
    base = app.mqtt.base
    app.mqtt._feed_prefix = PREFIX
    app.mqtt._on_message(None, None, Msg(base + "/feed/kitchen.temp", json.dumps(piece(label="KITCHEN", text="21")).encode()))
    app.mqtt._on_message(None, None, Msg(PREFIX + "/lexus.battery", json.dumps(piece()).encode()))
    assert sorted(p["key"] for p in app.feed.list()) == ["h:kitchen.temp", "m:lexus.battery"]
    assert [g[1] for g in app.feed.groups("h")] == ["Kitchen"] and [g[1] for g in app.feed.groups("m")] == ["Lexus"]
    app.settings.update({"use_ha": False})
    app.mqtt._on_message(None, None, Msg(base + "/feed/kitchen.hum", json.dumps(piece()).encode()))
    assert app.feed.count("h") == 1 and [p["src"] for p in app.feed.shown()] == ["m"]
    app.mqtt._on_message(None, None, Msg(base + "/feed/kitchen.temp", b""))      # (ignored while Home Assistant is off)
    assert app.mqtt._wanted()[-1] is False


def test_each_source_has_room_for_24(app):
    for i in range(70):
        send(app, "a.r%d" % i, piece())
        app.feed.update("b.r%d" % i, json.dumps(piece()).encode(), "h")
    assert app.feed.count("m") == 60 and app.feed.count("h") == 60


def test_settings_from_2_1_move_to_the_feeds_pages(tmp_path):
    from rpi2dmd_plus.settings import Settings
    for stored, want in (({"feat_mqtt": True, "feat_feed": True}, False), ({"feat_mqtt": True, "feat_feed": False}, True),
                         ({"feat_mqtt": False}, False)):
        p = tmp_path / ("s%d.json" % len(str(stored)))
        p.write_text(json.dumps(dict(stored, schema=2, feat_timers=True)))
        s = Settings(str(p))
        assert s["use_ha"] is want and s["feat_timers"] is False and s["schema"] == 9


# ---------------- 2.2.0: the always-on clock ----------------
AFTERNOON = time.mktime((2026, 12, 18, 15, 54, 0, 0, 0, -1))
MORNING = time.mktime((2026, 12, 18, 9, 5, 0, 0, 0, -1))


def test_corner_clock_text_follows_the_clock_setting(app):
    app.settings.update({"clock_format": "%H:%M"})
    assert screens.corner_clock_text(app, AFTERNOON) == "15:54" and screens.corner_clock_text(app, MORNING) == "09:05"
    app.settings.update({"clock_format": "%l:%M %p"})
    assert screens.corner_clock_text(app, AFTERNOON) == "3:54PM" and screens.corner_clock_text(app, MORNING) == "9:05AM"
    app.settings.update({"corner_clock_size": "regular"})
    assert screens.corner_size(app, AFTERNOON) == (23, 6)
    app.settings.update({"corner_clock_size": "large", "clock_format": "%H:%M"})
    w, h = screens.corner_size(app, AFTERNOON)
    assert h == 8 and 28 <= w <= 32


def corner_pixels(img, w, h):
    return {img.getpixel((x, y))[:3] for x in range(img.width - w, img.width) for y in range(h)}


@pytest.mark.parametrize("size,fmt", [("regular", "%H:%M"), ("regular", "%l:%M %p"), ("large", "%H:%M"), ("large", "%l:%M %p")])
def test_clock_stays_clear_while_a_feed_shows(app, size, fmt):
    app.settings.update({"corner_clock_size": size, "clock_format": fmt, "always_clock": True, "info_colours": "mixed"})
    for i in range(3):
        send(app, "car.r%d" % i, piece(label="LEXUS BATTERY", short="LEX", text="67%", order=i))
    eng = app.engine
    eng.show_info_now()
    assert isinstance(eng.info, screens.FeedScreen)
    img, _ = eng.render()
    w, h = screens.corner_size(app)
    assert corner_pixels(img, w, h) == {(0, 0, 0), gfx.RED[:3]}                      # only the red clock on black
    # nothing of the feed was cut off by it: the same rows drawn with the corner kept clear have no lights there
    screens.CORNER[:] = [w, h]
    try:
        plain = eng.info.frame(0)
    finally:
        screens.CORNER[:] = [0, 0]
    assert corner_pixels(plain, w, h) == {(0, 0, 0)}
    assert plain.crop((0, 0, plain.width - w, 7)).getbbox() is not None                # the first row is still there, to the left
    # switched off: the feed has the whole panel again
    app.settings.update({"always_clock": False})
    img, _ = eng.render()
    assert gfx.RED[:3] not in corner_pixels(img, w, h) and corner_pixels(img, w, h) != {(0, 0, 0)}


def test_clock_is_laid_over_an_animation_and_never_over_a_message(app):
    from PIL import Image
    app.settings.update({"corner_clock_size": "regular", "clock_format": "%H:%M"})
    pic = Image.new("RGB", (128, 32), (255, 255, 255))
    out = screens.draw_corner_clock(pic.copy(), app, AFTERNOON)
    w, h = screens.corner_size(app, AFTERNOON)
    assert corner_pixels(out, w, h) == {(0, 0, 0), gfx.RED[:3]}
    assert out.crop((0, 0, 128 - w, 32)).tobytes() == pic.crop((0, 0, 128 - w, 32)).tobytes()      # the rest is untouched
    assert out.crop((0, h, 128, 32)).tobytes() == pic.crop((0, h, 128, 32)).tobytes()
    assert issubclass(screens.FeedScreen, screens.InfoScreen) and issubclass(screens.WeatherScreen, screens.InfoScreen)
    for cls in (screens.TextStyleScreen, screens.FreeTextScreen):
        assert not issubclass(cls, (screens.InfoScreen, screens.GifScreen))
    board = [[0] * 15 for _ in range(3)]
    app.engine.show_message(board)
    assert not isinstance(app.engine._owner(time.time())[0], (screens.InfoScreen, screens.GifScreen))
