"""2.22.0: the mini clock, News, Countdown, Spotify Now Playing and Sonos Now Playing each have a text colour, with a picture of
the panel on their page. Tried on a brand-new board and on one carrying the settings file that the published 2.18.0 wrote."""
import json
import urllib.parse

import pytest

from rpi2dmd_plus import gfx, messages, screens
from rpi2dmd_plus.settings import Settings
from test_v220 import PINK, RGB, b, colours  # noqa: F401 (b is the fixture)

M, N, D = "/settings/miniclock", "/feeds/set?f=news", "/feeds/set?f=countdown"
Q = "&c=" + urllib.parse.quote(PINK)
WHITE, ORANGE, RED, BLACK = (255, 255, 255), (255, 110, 0), (255, 0, 0), (0, 0, 0)
KEYS = {"mini_clock_colour": "#ff0000", "news_text_colour": "#ffffff", "countdown_text_colour": "#ffffff",
        "spotify_text_colour": "#ffffff", "sonos_text_colour": "#ffffff"}


def seen(img):
    return {c for _n, c in img.convert("RGB").getcolors(1 << 16)}


def song(b, who, **k):
    b.app.playing.state = lambda now=None: dict({"track": "TRACK", "artist": "ARTIST", "playing": True, "paused": False, "length": 0, "pos": 0, "art": ""}, **k)
    b.app.playing.which = lambda: who
    return seen(screens.PlayingScreen(b.app).frame(0))


def test_nothing_changes_until_the_owner_does(b):
    s = b.app.settings
    assert {k: s[k] for k in KEYS} == KEYS
    s.update({"countdown_date": "2999-01-01"})
    b.app.live.data["news"] = ["HELLO"]
    assert seen(screens.CountdownScreen(b.app, "countdown", 1000).frame(0)) == {BLACK, ORANGE, WHITE}
    assert seen(screens.NewsScreen(b.app, "news", 1000).frame(1500)) == {BLACK, ORANGE, WHITE}
    assert song(b, "spotify") == song(b, "sonos") == {BLACK, WHITE, (150, 150, 150)}
    img = screens.Screen(b.app).blank()
    assert seen(screens.draw_corner_clock(img, b.app)) == {BLACK, RED}


@pytest.mark.parametrize("page,field,pic", [(M, "mini_clock_colour", "mini"), (N, "news_text_colour", "news"), (D, "countdown_text_colour", "countdown")])
def test_the_page(b, page, field, pic):
    s, u = b.app.settings, "/feeds/preview.png?k=" + pic
    p = b.page(page)
    assert p.count('class="mled pv"') == (2 if pic == "mini" else 1) and 'src="%s"' % u in p and p.count("class=cust") == 1 and "Save</button>" in p
    assert RGB not in colours(b, u) and RGB in colours(b, u + Q) and s[field] == KEYS[field]      # only looked at
    b.post(page, **{field: PINK})
    assert s[field] == PINK and Settings(s.path)[field] == PINK
    p = b.page(page)
    assert "<span>Custom…</span>" in p and 'data-c="%s"' % PINK in p and RGB in colours(b, u)
    for bad in ("#12", "red", "", "#FF40A5\n"):
        b.post(page, **{field: bad})
        assert s[field] == PINK
    b.post(page, **{field: "#00a0ff"})
    assert s[field] == "#00a0ff" and "<span>Blue</span>" in b.page(page)
    assert {k: s[k] for k in KEYS if k != field} == {k: v for k, v in KEYS.items() if k != field}


def test_the_panel(b):
    s = b.app.settings
    s.update({"news_text_colour": PINK, "countdown_text_colour": PINK, "mini_clock_colour": PINK, "spotify_text_colour": PINK, "countdown_date": "2999-01-01"})
    b.app.live.data["news"] = ["HELLO"]
    scr = screens.CountdownScreen(b.app, "countdown", 1000)
    was = scr.still(0)
    assert seen(scr.frame(0)) == {BLACK, ORANGE, RGB}
    s.update({"countdown_text_colour": "#00a0ff"})
    assert scr.still(0) != was and (0, 160, 255) in seen(scr.frame(0))              # drawn again at once
    assert seen(screens.NewsScreen(b.app, "news", 1000).frame(1500)) == {BLACK, ORANGE, RGB}
    assert song(b, "spotify") == {BLACK, RGB, (150, 38, 97)} and song(b, "sonos") == {BLACK, WHITE, (150, 150, 150)}      # each its own
    for size in ("regular", "large"):
        s.update({"corner_clock_size": size})
        assert seen(screens.draw_corner_clock(scr.blank(), b.app)) == {BLACK, RGB}
    bar = song(b, "spotify", length=100, pos=50)
    assert screens.PlayingScreen.GREEN in bar and (150, 150, 150) in bar                          # the time bar stays as it is


def test_the_pictures_follow_the_boxes(b):
    a = colours(b, "/feeds/preview.png?k=countdown&countdown_name=&countdown_date=2999-01-01")
    assert ORANGE not in a and WHITE in a                                                         # the name is empty on the page, not yet saved
    assert colours(b, "/feeds/preview.png?k=countdown&countdown_date=rubbish")
    for v, art, bar in (("cb", 1, 1), ("c", 1, 0), ("b", 0, 1), ("", 0, 0)):
        c = colours(b, "/feeds/preview.png?k=sonos&v=" + v + Q)
        assert RGB in c and (screens.PlayingScreen.GREEN in c) is bool(bar) and (len(c) > 8) is bool(art)


def test_spotify_from_mintyserver(b, monkeypatch):
    """Paul's board: Mintyserver sends the song, and the cog is on the Mintyserver feeds page."""
    s, S = b.app.settings, "/feeds/set?f=spotify&from=m"
    monkeypatch.setattr(b.app.feed, "source_on", lambda k: k == "m")
    monkeypatch.setattr(b.app.playing, "offered", lambda k: k == "m")
    p = b.page(S)
    assert "Mintyserver sends" in p and "Time bar" in p and p.count("Save</button>") == 1 and p.count("<img class=\"ex") == 4
    b.post(S, a="colour", spotify_text_colour=PINK)
    assert s["spotify_text_colour"] == PINK and s["sonos_text_colour"] == "#ffffff" and "<span>Custom…</span>" in b.page(S)
    b.post(S, a="colour", spotify_text_colour="mauve")
    assert s["spotify_text_colour"] == PINK
    monkeypatch.setattr(b.app.playing, "offered", lambda k: False)
    p = b.page("/feeds/set?f=spotify")
    assert "How to set up" in p and "Text colour" not in p                                         # nothing to colour before the set-up


def test_the_settings_list_has_them(b):
    p = b.page("/diag/export")
    assert all(k in p for k in KEYS)


def test_no_colour_is_too_dark_to_see(b):
    """Paul, 31 December: it must never be possible to choose a colour that can't be seen on the screen."""
    s = b.app.settings
    for r in range(0, 256, 15):
        for g in range(0, 256, 15):
            for bl in range(0, 256, 15):
                c = gfx.visible((r, g, bl))
                assert max(c) >= 128 and gfx._light(c) >= 0.06 and gfx.visible(c) == c              # lifted once, it stays
    for c in ("#ffff00", "#ffffff", "#ff0000", "#00dc28", "#00a0ff", "#ff8000", "#aa3cff", "#0000ff", PINK):
        assert gfx.visible_hex(c) == c                                                                # none of the list changes
    assert gfx.visible((0, 0, 0)) == (128, 128, 128) and gfx.visible((0, 0, 9))[2] > 220 and gfx.visible_hex("fire") == "fire"
    for page, field in ((M, "mini_clock_colour"), (N, "news_text_colour"), (D, "countdown_text_colour"), ("/feeds/set?f=weather", "weather_text_colour")):
        b.post(page, **{field: "#000000"})
        assert s[field] == "#808080"
    b.post("/display/clock", h24="1", colour="#000001", font="run", size="18")
    assert gfx.hex_rgb(s["clock_colour"])[2] > 220
    b.post("/message/send", text="HI", **{"as": "dmd", "font": "arcade", "size": "medium", "colour": "#000100", "hold_n": "5", "hold_unit": "minutes", "when": "now"})
    assert s["msg_colour"] == "#008000"
    for u in ("/feeds/preview.png?k=news&c=%23000000", "/feeds/preview.png?k=mini&c=%23000000", "/message/preview.png?t=HI&f=arcade&z=medium&c=%23000000", "/display/clock/preview.png?h=1&f=run&z=18&c=%23000000"):
        assert (128, 128, 128) in colours(b, u)                                                       # the picture shows what the panel will


def test_a_dark_colour_saved_earlier_is_lifted(b, tmp_path):
    d = b.app.settings.snapshot()
    keys = ("weather_text_colour", "clock_colour", "msg_colour")                                     # those that 2.20.0 could save
    d.update({k: "#050000" for k in keys})
    f = tmp_path / "old.json"
    f.write_text(json.dumps(d))
    s = Settings(str(f))
    assert all(s[k] == "#970000" for k in keys)
    assert messages.colour_rgb("#050000") == (151, 0, 0)                                             # a message that is still waiting
    b.app.settings.update({"spotify_text_colour": "#0000ea"})
    assert all(gfx.visible(c) == c for c in song(b, "spotify") if c != BLACK)
