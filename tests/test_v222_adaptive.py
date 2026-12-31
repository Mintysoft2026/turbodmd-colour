"""2.22.0: the mini clock's Adaptive size: large, but regular on a screen whose top line would have to be cut short beside it; and at
least one empty character between the top line and the large clock. On a brand-new board and on one with settings an older version saved."""
import base64
import io
import time
import urllib.request

import pytest
from PIL import Image

from rpi2dmd_plus import screens
from rpi2dmd_plus.settings import Settings
from test_v220 import b  # noqa: F401 (b is the fixture)

M = "/settings/miniclock"
HOURS = {"24": ("%H:%M", (15, 54)), "12 wide": ("%l:%M %p", (22, 54)), "12": ("%l:%M %p", (9, 5))}
HOT = {"code": 2, "temp": 18, "hi": 21, "lo": 12, "rain": 10, "wind": 8, "hours": [8] * 12 + [12] * 12}


def lit(img, x0, x1, y1=7):
    """The lights that are on in the top rows, as {x}"""
    return {x for x in range(max(0, x0), x1) for y in range(y1) if img.getpixel((x, y)) != (0, 0, 0)}


@pytest.fixture
def show(b, monkeypatch):
    """show(make, size, hours, ms) -> (the panel, "large"/"regular", its top line drawn with the whole width to itself)"""
    at = [0]
    real = time.localtime
    monkeypatch.setattr(time, "localtime", lambda t=None: real(at[0]))
    e = b.app.engine

    def go(make, size, hours="24", ms=0):
        fmt, (h, m) = HOURS[hours]
        at[0] = time.mktime((2026, 12, 18, h, m, 0, 0, 0, -1))
        b.app.settings.update({"always_clock": True, "corner_clock_size": size, "clock_format": fmt, "mini_clock_colour": "#ff0000"})
        sc = make()
        sc.t0 = time.time() - ms / 1000.0
        e.anim, e.idle, e.note_mode, e.current, e.trans_from, e.drawn = sc, None, False, sc, None, None
        monkeypatch.setattr(e, "_owner", lambda now: (sc, True))
        img = e.render()[0].convert("RGB")
        got = []
        for k in ("regular", "large"):
            bare = screens.draw_corner_clock(screens.Screen(b.app).blank(), b.app, None, k)
            n = screens.corner_size(b.app, None, k)[0]
            box = (128 - n, 0, 128, 7 if k == "large" else 5)
            if img.crop(box).tobytes() == bare.crop(box).tobytes():      # the clock and its whole gap, nothing else
                got.append(k)
        assert len(got) == 1, "the top line is too near the clock, or no clock"
        return img, got[0], sc

    return go


def feed_of(app, label, text):
    p = {"src": "m", "id": "a.b", "label": label, "short": label[:4], "text": text, "level": "ok", "value": None, "min": None, "max": None, "unit": "", "order": 1, "ts": 0, "stale_after": 0}
    app.feed.shown = lambda: [dict(p), dict(p, label="X", short="X", text="1"), dict(p, label="Y", short="Y", text="2")]
    app.feed.stale = lambda p, now=None: False
    return lambda: screens.FeedScreen(app, "feed", 10000)


def countdown(app, name):
    app.settings.update({"countdown_name": name, "countdown_date": "2999-01-01"})
    return lambda: screens.CountdownScreen(app, "countdown", 10000)


def weather(app, town, **k):
    app.settings.update({"weather_place": town})
    app.live.data["weather"] = dict(HOT, **k)
    return lambda: screens.WeatherScreen(app, "weather", 10000)


def football(app, state, score=(2, 1), n=3):
    rows = [{"h": "ARS", "a": "CHE", "hs": score[0], "as": score[1], "state": state}] * n
    app.live.football_panel = lambda now=None: (rows, False)
    return lambda: screens.FootballScreen(app)


def goal(app, kind):
    m = {"h": "ARS", "a": "CHE", "hs": 1, "as": 0, "state": "live"}
    return lambda: screens.GoalScreen(app, kind, m, "h")


# 24 hours: 92 of the 128 lights are left beside the large clock and its gap, so 15 letters. 12 hours: 86 or 80.
CASES = [
    (feed_of, ("LEXUS", "67%"), "24", 0, "large"), (feed_of, ("LEXUS CARS", "67 %"), "24", 0, "large"), (feed_of, ("LEXUS CARS X", "67 %"), "24", 0, "regular"),
    (feed_of, ("LEXUS CARS", "67 %"), "12 wide", 0, "regular"), (feed_of, ("LEXUS BATTERY X", "100 MILES AWAY"), "24", 0, "regular"),
    (countdown, ("HOLIDAY",), "24", 0, "large"), (countdown, ("GRANDMAS PARTY X",), "24", 0, "regular"), (countdown, ("GRANDMAS PARTY!",), "24", 0, "large"),
    (countdown, ("GRANDMAS PARTY!",), "12", 0, "regular"),
    (weather, ("LONDON",), "24", 0, "large"), (weather, ("WOLVERHAMPTO",), "24", 0, "large"), (weather, ("WOLVERHAMPTO",), "12 wide", 0, "regular"),
    (weather, ("LONDON",), "24", 6000, "large"), (weather, ("LONDON",), "12 wide", 6000, "regular"),
    (football, ("ht",), "24", 0, "large"), (football, ("live",), "12 wide", 0, "large"), (football, ("ht",), "12 wide", 0, "regular"), (football, ("ht", (2, 1), 1), "12 wide", 0, "large"),
    (goal, ("goal",), "12 wide", 0, "large"), (goal, ("red",), "24", 0, "regular"),
]


@pytest.mark.parametrize("make,args,hours,ms,want", CASES)
def test_adaptive(b, show, make, args, hours, ms, want):
    sc = make(b.app, *args)
    img, got, _ = show(sc, "adaptive", hours, ms)
    assert got == want
    assert img.tobytes() == show(sc, want, hours, ms)[0].tobytes()            # just what that size chosen by hand shows
    for size in ("large", "regular"):                                         # and by hand the gap is kept too, whatever the text
        assert show(sc, size, hours, ms)[1] == size


def test_nothing_is_lost_when_it_says_it_fits(b, show):
    for label in ("A" * n for n in range(1, 16)):
        make = feed_of(b.app, label, "67%")
        img, got, sc = show(make, "adaptive")
        assert (got == "large") == (len(label) <= 12)
        assert len(lit(img, 0, len(label) * 6)) >= len(label) * 5                    # the whole name is there


def test_only_that_screen(b, show):
    make = feed_of(b.app, "LEXUS", "67%")
    long_ = {"src": "m", "id": "c.d", "label": "FRONT DOOR LOCK", "short": "FRON", "text": "LOCKED", "level": "ok", "value": None, "min": None, "max": None, "unit": "", "order": 1, "ts": 0, "stale_after": 0}
    three = b.app.feed.shown()
    b.app.feed.shown = lambda: three + [long_] * 3 + three
    assert [show(make, "adaptive", "24", ms)[1] for ms in (0, 10000, 20000)] == ["large", "regular", "large"]


def test_an_animation_gets_the_large_one(b):
    s = b.app.settings
    s.update({"corner_clock_size": "adaptive"})
    gif = screens.GifScreen.__new__(screens.GifScreen)
    assert screens.corner_fit(b.app, gif, 0) == "large"


def raw(b, path):
    r = urllib.request.Request(b.base + path)
    r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + b.pw).encode()).decode())
    return urllib.request.urlopen(r).read()


def test_the_page(b, monkeypatch):
    s = b.app.settings
    p = b.page(M)
    assert s["corner_clock_size"] == "regular"                                # nobody's size changes by itself
    assert ">Adaptive</option>" in p and "Adaptive shows it large" in p
    s.update({"always_clock": True})
    b.post(M, size="adaptive")
    assert s["corner_clock_size"] == "adaptive" == Settings(s.path)["corner_clock_size"] and "Adaptive" in b.page("/settings")
    b.post(M, size="huge")
    assert s["corner_clock_size"] == "adaptive"
    # the picture follows the size, before it is saved
    u = "/feeds/preview.png?k=mini&size="
    s.update({"weather_place": "LONDON", "clock_format": "%H:%M"})
    pic = lambda size: raw(b, u + size)  # noqa: E731
    assert pic("large") != pic("regular")
    # Adaptive: two pictures, both in the colour being picked; the short line beside the large clock, the long one whole beside the small one
    assert p.count('class="mled pv"') == 2 and "Short top line" in p and "Long top line" in p and p.count('data-u="/feeds/preview.png?k=mini&amp;line=long"') == 1
    for text in ("15:54", "9:05AM", "10:54PM"):
        monkeypatch.setattr(screens, "corner_clock_text", lambda app, now=None: text)
        for line, size in (("", "large"), ("&line=long", "regular")):
            im = Image.open(io.BytesIO(raw(b, u + "adaptive&c=%23ff40a5" + line))).convert("RGB").resize((128, 32), 0)
            w = screens.corner_size(b.app, None, size)[0]
            bare = screens.draw_corner_clock(screens.Screen(b.app).blank(), b.app, None, size, "#ff40a5")
            box = (128 - w, 0, 128, 7 if size == "large" else 5)
            assert im.crop(box).tobytes() == bare.crop(box).tobytes() and im.crop((0, 0, 128 - w, 9)).getbbox()
            assert screens.text_width("GRANDMAS BIRTHDAY" if line else "BIRTHDAY") <= 128 - w
    assert s["corner_clock_size"] == "adaptive" and s["mini_clock_colour"] == "#ff0000"


@pytest.mark.parametrize("code", [0, 2, 3, 45, 51, 61, 65, 71, 80, 95])
@pytest.mark.parametrize("temp", [5, 18, -12])
def test_the_weather_symbol_never_covers_the_words(b, monkeypatch, code, temp):
    b.app.live.data["weather"] = dict(HOT, code=code, temp=temp)
    for lost in (0, 19, 27, 36, 42, 48):
        sc = screens.WeatherScreen(b.app, "weather", 10000)
        _temp, words, x = sc.words()
        size, at = sc.symbol(lost)
        assert at + size <= 128 - lost and (size <= 8 or x + screens.text_width(words) < at) and x + screens.text_width(words) <= 128
        assert (size == 14) == (x + screens.text_width(words) < 128 - lost - (0 if lost > 27 else 2) - 14)      # small only where it must be
