"""2.5.0: the Display tab (one brightness, the dark period, no Colours panel), the Clock page,
drop-down arrows, the cog wheel, and readings that arrive switched off. Every part is tried
on a brand-new board and on a board carrying settings saved by 2.4.0."""
import io
import json
import os
import shutil
import socket
import time

import pytest
from PIL import Image

from rpi2dmd_plus import brightness, clockfonts, messages, migrate, screens, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import WebServer
from test_v23 import get, post

# What 2.4.0 wrote on a board like Paul's: brought over from the old RPI2DMD system with its
# hour-by-hour table at 20 (off from 1 to 6 in the morning), a pattern-filled clock for 7 seconds,
# a colour theme at night, and the Mintyserver feed in use with one reading switched off.
SAVED_BY_2_4_0 = {
    "schema": 4, "brightness": 30, "schedule_on": True, "schedule_mode": "hourly",
    "hourly_brightness": [20, 0, 0, 0, 0, 0] + [20] * 18, "wake_pct": 40, "wake_secs": 60,
    "clock_style": "run18", "clock_format": "%H:%M", "clock_fill": "pattern", "clock_pattern": "PatternSpiral.gif",
    "clock_background": "Random", "clock_secs": 7.0, "clock_on": True, "clock_font": "builtin:PressStart2P-Regular.ttf", "clock_size": 16,
    "colour_mode": "gradient", "colour": "#00ff00", "colour2": "#0000ff", "themes": {"Night": {"colour": "#200000"}},
    "night_theme_on": True, "night_theme": "Night", "feat_mqtt": True, "feat_feed": True,
    "feed_items_off": ["m:lexus.odometer"], "gif_off": ["Halloween"], "info_secs": 20.5, "splash_on": True, "splash_secs": 3,
}
NOON = time.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1))
THREE_AM = time.mktime((2026, 12, 21, 3, 0, 0, 0, 0, -1))


def piece(text="67%", order=10):
    return json.dumps({"label": "LEXUS", "text": text, "order": order}).encode()


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.4.0"])
def board(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    d.mkdir()
    fd = d / "media" / "fonts" / "Polices"
    fd.mkdir(parents=True)
    shutil.copy(os.path.join(os.path.dirname(messages.__file__), "fonts", "VT323-Regular.ttf"), str(fd / "Chunky.ttf"))
    if request.param:
        (d / "settings.json").write_text(json.dumps(SAVED_BY_2_4_0))
    app = App(str(d), str(d / "media"), simulate=True)
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.15)
    return app, "http://127.0.0.1:%d" % port, request.param


def page(base, path):
    code, body = get(base + path)
    assert code == 200, path
    return body.decode()


# ---------------- brightness and the dark period ----------------
def test_brightness_is_80_and_an_old_schedule_becomes_the_dark_period(board):
    app, _base, up = board
    s = app.settings
    assert s["brightness"] == 80 and s["schema"] == 6
    if up:
        assert (s["dark_on"], s["dark_from"], s["dark_to"]) == (True, "01:00", "06:00")
        assert app.bright.scheduled(THREE_AM) == 0 and app.bright.scheduled(NOON) == 80
        assert s["night_theme_on"] is False and s["schedule_on"] is False
        assert os.path.exists(os.path.join(os.path.dirname(s.path), "settings.before-schema-6.json"))
    else:
        assert s["dark_on"] is False and app.bright.scheduled(THREE_AM) == 80


def test_dark_period_crosses_midnight_and_a_message_lights_it(board):
    app, _base, _up = board
    s = app.settings
    s.update({"dark_on": True, "dark_from": "22:30", "dark_to": "07:00", "brightness": 60})
    at = lambda h, m: time.mktime((2026, 12, 21, h, m, 0, 0, 0, -1))
    assert [app.bright.scheduled(at(*t)) for t in ((22, 29), (22, 30), (23, 59), (0, 0), (6, 59), (7, 0))] == [60, 0, 0, 0, 0, 60]
    s.update({"dark_from": "00:00", "dark_to": "08:00"})
    assert app.bright.scheduled(at(0, 0)) == 0 and app.bright.scheduled(at(8, 0)) == 60
    s.update({"dark_from": "09:00", "dark_to": "09:00"})                    # the same time twice: never dark
    assert app.bright.scheduled(at(9, 0)) == 60
    s.update({"dark_from": "00:00", "dark_to": "23:30"})
    if app.bright.scheduled() == 0:                                         # whenever the test runs, bar the last half hour
        assert app.bright.current() == 0
        app.bright.wake()
        assert app.bright.current() == 40                                   # a message lights the dark screen for a minute
    s.update({"dark_on": False})
    assert app.bright.scheduled(at(3, 0)) == 60 and "on all the time" in app.bright.status()


@pytest.mark.parametrize("stored,want", [
    ({"schedule_on": False, "hourly_brightness": [0] * 24}, None),
    ({"schedule_on": True, "schedule_mode": "hourly", "hourly_brightness": [30] * 24}, None),
    ({"schedule_on": True, "schedule_mode": "hourly", "hourly_brightness": [0] * 24}, None),
    ({"schedule_on": True, "schedule_mode": "hourly", "hourly_brightness": [0] * 8 + [30] * 15 + [0]}, ("23:00", "08:00")),
    ({"schedule_on": True, "schedule_mode": "hourly", "hourly_brightness": [30, 0] + [30] * 10 + [0, 0, 0] + [30] * 9}, ("12:00", "15:00")),
    ({"schedule_on": True, "schedule_mode": "periods", "periods": [{"start": "08:00", "end": "22:00", "pct": 50, "days": "every"},
                                                                     {"start": "22:10", "end": "07:20", "pct": 0, "days": "every"}]}, ("22:00", "07:30")),
    ({"schedule_on": True, "schedule_mode": "periods", "periods": [{"start": "22:00", "end": "07:00", "pct": 0, "days": "weekend"}]}, None),
])
def test_old_schedules_become_a_dark_period(tmp_path, stored, want):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(dict(stored, schema=4, brightness=20)))
    s = Settings(str(p))
    assert s["brightness"] == 80 and s["dark_on"] is (want is not None)
    if want:
        assert (s["dark_from"], s["dark_to"]) == want


def test_display_page(board):
    app, base, up = board
    s = app.settings
    body = page(base, "/display")
    assert "<h1>" not in body and 'class=hpv' in body and "Showing" not in body and 'id=showing' not in body
    # 2.6.0: Dark period is a row that opens its own page, just above the Clock row
    assert "Dark period" in body and 'href=/display/dark' in body and body.index('href=/display/dark') < body.index('href=/display/clock')
    assert '<option value="80" selected>80%</option>' in body and '<option value="00:30"' not in body
    dark = page(base, "/display/dark")
    assert "Screen stays on all the time" in dark and "Turn off the screen between these times" in dark and dark.count('<option value="00:30"') == 2
    assert ("id=dk checked" in dark) is up and dark.rstrip().count("<button class=send>Save</button>") == 1
    for gone in ("Colours", "Night theme", "Use a schedule", "Hour by hour", "Wake to", "lights a dark panel", "type=color name=colour ",
                 "<legend>Clock</legend>", "Smooth edges", "Pattern", "hb0", "ps0", "clock_pick"):
        assert gone not in body, gone
    assert 'href=/display/clock' in body and ("Run 18 · Red · 24h" if up else "Run 18 · Red · 12h") in body
    assert "<legend>What plays</legend>" in body and "<legend>Panel" in body and body.rstrip().count("<button class=send>Save</button>") == 1
    # saving the page: brightness and the dark period change, and nothing of the clock or the old colours does
    before = {k: s[k] for k in ("clock_on", "clock_style", "clock_colour", "clock_secs", "colour", "colour_mode", "themes", "info_colours", "wake_pct")}
    post(base, "/display", brightness="60", gif_on="1", anim_every_min="0", anim_speed_pct="100", transition="cut", info_secs="20.5")
    post(base, "/display/dark", dark_on="1", dark_from="23:30", dark_to="06:30")
    assert (s["brightness"], s["dark_on"], s["dark_from"], s["dark_to"]) == (60, True, "23:30", "06:30")
    assert before == {k: s[k] for k in before} and s["info_secs"] == 20.5
    post(base, "/display", brightness="100", gif_on="1")
    assert (s["brightness"], s["dark_on"]) == (100, True)                 # saving the Display tab leaves the dark period alone
    post(base, "/display/dark", dark_from="nonsense", dark_to="25:00")
    assert (s["brightness"], s["dark_on"], s["dark_from"], s["dark_to"]) == (100, False, "23:30", "06:30")
    assert "Screen stays on all the time" in page(base, "/display/dark")
    # Home Assistant may leave a level that is not a round ten: the drop-down still shows it
    s.update({"brightness": 37})
    assert '<option value="37" selected>37%</option>' in page(base, "/display")


# ---------------- the clock ----------------
def lit(img):
    px = img.load()
    return {px[x, y] for x in range(img.width) for y in range(img.height) if px[x, y] != (0, 0, 0)}


def test_clock_after_install(board):
    app, _base, up = board
    s = app.settings
    assert s["clock_colour"] == "red" and s["clock_secs"] == 30 and s["clock_style"] == "run18" and s["clock_on"] is True
    assert s["clock_format"] == ("%H:%M" if up else "%l:%M %p")
    img = screens.ClockScreen(app).frame(0)
    box = img.getbbox()
    assert lit(img) == {(255, 0, 0)} and box[3] - box[1] == 18                       # red, no pattern, no background
    assert abs((box[0] + box[2]) - 128) <= 1 and abs((box[1] + box[3]) - 32) <= 1    # in the middle
    app.engine.idle_queue = []
    assert any(isinstance(app.engine._next_idle(), screens.ClockScreen) for _ in range(4))


def test_clock_page(board):
    app, base, _up = board
    s = app.settings
    body = page(base, "/display/clock")
    assert "Show clock" in body and "12h clock" in body and "24h clock" in body and "Clock digits colour" in body
    assert "Show the clock for" in body and '<option value="30" selected>30 seconds</option>' in body
    assert [n for n in ("Red", "Green", "White", "Fire", "Rainbow", "Ice") if ">%s</button>" % n in body] == ["Red", "Green", "White", "Fire", "Rainbow", "Ice"]
    for name in (">Run<", ">Bold<", ">Arcade<", ">Silkscreen<", ">Terminal<", ">Chunky<"):
        assert name in body
    assert "Smooth" not in body and "Pattern" not in body and "Background" not in body and "Position" not in body
    assert '<option value="15">15</option><option value="18" selected>18</option>' in body
    sizes = json.loads(body.split(",\nsizes=")[1].split(",fs=")[0])
    assert sizes["run"] == [15, 18] and sizes["bold"] == [15, 18] and sizes["builtin:PressStart2P-Regular.ttf"] == [8, 16, 24]
    assert sizes["builtin:VT323-Regular.ttf"] == [16, 32] and sizes["Polices/Chunky.ttf"] == [12, 14, 16, 18, 20, 24]
    assert "class=one" in body and body.count("<button class=send>Save</button>") == 1
    # everything saved in one go
    post(base, "/display/clock", clock_on="1", h24="0", colour="ice", font="bold", size="15", secs="50")
    assert (s["clock_on"], s["clock_format"], s["clock_colour"], s["clock_style"], s["clock_secs"]) == (True, "%l:%M %p", "ice", "bold15", 50)
    assert "Bold 15 · Ice · 12h" in page(base, "/display")
    post(base, "/display/clock", clock_on="1", h24="1", colour="pink", font="builtin:PressStart2P-Regular.ttf", size="20", secs="45")
    assert (s["clock_colour"], s["clock_style"], s["clock_font"], s["clock_size"], s["clock_secs"]) == ("ice", "own", "builtin:PressStart2P-Regular.ttf", 16, 50)
    assert "Arcade 16 · Ice · 24h" in page(base, "/display")
    # unticked: only that is saved, and the clock leaves the loop
    post(base, "/display/clock")
    assert s["clock_on"] is False and s["clock_colour"] == "ice" and s["clock_format"] == "%H:%M"
    assert "<span>Off</span>" in page(base, "/display") and "id=co>" in page(base, "/display/clock")
    assert s["clock_on"] is False and "Clock" in page(base, "/what")


def test_clock_preview_follows_the_choices(board):
    _app, base, _up = board

    def pic(**q):
        code, body = get(base + "/display/clock/preview.png?" + "&".join("%s=%s" % kv for kv in q.items()))
        assert code == 200
        return Image.open(io.BytesIO(body)).convert("RGB")

    a = pic(h="1", c="red", f="run", z="18")
    assert a.size == (512, 128) and lit(a) == {(255, 0, 0)}
    assert lit(pic(h="1", c="green", f="run", z="18")) == {(0, 220, 40)} and lit(pic(h="1", c="white", f="run", z="18")) == {(255, 255, 255)}
    assert len(lit(pic(h="1", c="fire", f="run", z="18"))) > 5 and len(lit(pic(h="1", c="rainbow", f="run", z="18"))) > 20
    assert len(lit(pic(h="1", c="ice", f="bold", z="15"))) > 5
    box24, box12 = pic(h="1", c="red", f="run", z="18").getbbox(), pic(h="0", c="red", f="run", z="18").getbbox()
    assert box12[2] - box12[0] != box24[2] - box24[0] or time.localtime().tm_hour in (10, 11, 22, 23)      # AM or PM is drawn
    small, big = pic(h="1", c="red", f="run", z="15").getbbox(), pic(h="1", c="red", f="run", z="18").getbbox()
    assert (small[3] - small[1], big[3] - big[1]) == (15 * 4, 18 * 4)
    assert pic(h="1", c="red", f="nonsense", z="x").getbbox() == big                 # anything odd is drawn as Run 18


def test_fonts_fit_the_panel_and_only_added_fonts_are_smoothed(board):
    app, _base, _up = board
    for font in ("run", "bold", "builtin:PressStart2P-Regular.ttf", "builtin:Silkscreen-Regular.ttf", "builtin:VT323-Regular.ttf", "Polices/Chunky.ttf"):
        for size in clockfonts.sizes_for(font):
            for h24, now in ((True, time.mktime((2026, 12, 21, 20, 0, 0, 0, 0, -1))), (False, time.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1)))):
                m = clockfonts.text_mask(clockfonts.time_text(h24, now), font, size, app.media_dir, 128)
                assert 0 < m.width <= 128 and m.height <= 32, (font, size, h24)
                shades = set(m.tobytes())
                if font.startswith("builtin:") or font in ("run", "bold"):
                    assert shades <= {0, 255}, (font, size)                          # crisp: every light fully on or off
    assert len(set(clockfonts.text_mask("12:00", "Polices/Chunky.ttf", 20, app.media_dir, 128).tobytes())) > 2    # smoothed
    assert clockfonts.time_text(False, time.mktime((2026, 12, 21, 21, 36, 0, 0, 0, -1))) == "9:36PM"
    assert clockfonts.time_text(True, time.mktime((2026, 12, 21, 21, 36, 0, 0, 0, -1))) == "21:36"
    assert clockfonts.time_text(False, time.mktime((2026, 12, 21, 0, 5, 0, 0, 0, -1))) == "12:05AM"


def test_an_odd_own_font_size_moves_to_one_it_draws_cleanly_at(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"schema": 4, "clock_style": "own", "clock_font": "builtin:PressStart2P-Regular.ttf", "clock_size": 20,
                             "clock_format": "%l:%M %p", "clock_secs": 3}))
    s = Settings(str(p))
    assert (s["clock_style"], s["clock_size"], s["clock_format"], s["clock_secs"]) == ("own", 16, "%l:%M %p", 30)
    assert clockfonts.picked(s) == ("builtin:PressStart2P-Regular.ttf", 16)


def test_old_system_import_gives_a_dark_period_not_a_table():
    old = {"Clock_Format": "%H:%M", "Clock_Display_Time": "7000", **{"Panel_Brightness_%d" % h: ("0" if h < 7 else "20") for h in range(24)}}
    s = migrate.convert(old)
    assert (s["dark_on"], s["dark_from"], s["dark_to"]) == (True, "00:00", "07:00") and "brightness" not in s and s["clock_format"] == "%H:%M"


# ---------------- drop-down arrows, the cog wheel ----------------
def test_drop_downs_show_an_arrow_and_the_cog_has_teeth(board):
    _app, base, _up = board
    css = get(base + "/static/family.css")[1].decode()
    assert "appearance:none" in css and "--dd:url(" in css and "select{" in css.split("version 4:")[1]
    from rpi2dmd_plus.web.feeds_pages import svg
    cog = svg("cog")
    assert cog.count("L") >= 30 and "<circle" in cog and "M12 2v3" not in cog       # an outline with teeth, not spokes
    files = page(base, "/files")
    assert files.count(svg("cog")) == 0 and svg("font") in files
    assert "&#x2304;" not in page(base, "/message")


# ---------------- readings arrive switched off ----------------
def test_new_readings_arrive_switched_off(board):
    app, base, up = board
    s = app.settings
    s.update({"feat_mqtt": True, "feat_feed": True})
    f = app.feed
    if up:
        # the readings the board already shows are learnt in the first ten minutes: they stay as they were
        f.update("lexus.battery", piece())
        f.update("lexus.range", piece("210 MI", 20))
        f.update("lexus.odometer", piece("41000", 30))
        assert [p["id"] for p in f.shown()] == ["lexus.battery", "lexus.range"] and s["feed_items_off"] == ["m:lexus.odometer"]
        f._learn_end = time.monotonic() - 1                                        # ten minutes later
    f.update("lexus.doors", piece("LOCKED", 40))
    f.update("powerwall.level", piece("88%", 50))
    assert "m:lexus.doors" in s["feed_items_off"] and "m:powerwall.level" in s["feed_items_off"]
    assert [p["id"] for p in f.shown()] == (["lexus.battery", "lexus.range"] if up else [])
    assert f.on_of("m") == ((2, 5) if up else (0, 2))
    app.mqtt.connected = True
    assert ("2 of 5 on" if up else "0 of 2 on") in page(base, "/feeds") and "group" not in page(base, "/feeds")
    # switched on by the owner, it stays on: the same reading arriving again, or after a restart, is not new
    post(base, "/feeds/toggle", k="i:m:lexus.doors", back="/feeds")
    f.update("lexus.doors", piece("OPEN", 40))
    f.clear()
    f.update("lexus.doors", piece("LOCKED", 40))
    assert "m:lexus.doors" not in s["feed_items_off"] and "lexus.doors" in [p["id"] for p in f.shown()]
    again = Settings(s.path)
    assert "m:lexus.doors" in again["feed_items_seen"] and again["feed_learn_until"] == 0
    # Home Assistant readings follow the same rule
    s.update({"use_ha": True})
    f.update("hall.temp", piece("19C", 5), "h")
    assert "h:hall.temp" in s["feed_items_off"] and f.on_of("h") == (0, 1)


def test_a_board_that_never_used_the_feed_does_not_learn(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"schema": 4, "feat_feed": False, "use_ha": False}))
    assert Settings(str(p))["feed_learn_until"] == 0
    p.write_text(json.dumps({"schema": 4, "use_ha": True}))
    assert Settings(str(p))["feed_learn_until"] == -1
