import json
import os
import tarfile
import threading
import time
import urllib.request

import pytest

from rpi2dmd_plus import note, brightness, timers, migrate, updates, scoreboard, gfx, fonts
from rpi2dmd_plus.settings import Settings, SECRET_KEYS


def test_text_to_board_centres_and_wraps():
    b = note.text_to_board("HELLO|WORLD")
    assert note.valid(b)
    assert b[0][5:10] == [8, 5, 12, 12, 15]          # HELLO centred on row 1 of 2 lines
    assert note.board_text(b) == "HELLO / WORLD"
    long = note.text_to_board("the quick brown fox jumps over the lazy dog")
    assert note.valid(long)


def test_valid_rejects_bools_and_bad_shapes():
    good = note.blank()
    assert note.valid(good)
    bad = note.blank(); bad[0][0] = True
    assert not note.valid(bad)
    assert not note.valid([[0] * 15] * 2)
    bad2 = note.blank(); bad2[1][3] = 72
    assert not note.valid(bad2)


def test_flap_frames_end_on_message():
    new = note.text_to_board("Z")
    for strat in (None, "column", "random", "sync-arrival", "edges-to-center"):
        fr = note.flap_frames(note.blank(), new, 96, strat)
        assert fr[-1] == new
    # blank to Z takes 26 flaps with all tiles together (about 2.5 s at 96 ms)
    assert len(note.flap_frames(note.blank(), new, 96)) == 26


def test_reveal_frames():
    new = note.text_to_board("HI")
    fr, ms = note.reveal_frames(note.blank(), new, "column", 60, 1)
    assert fr[-1] == new and ms == 60 and len(fr) == 15


def test_periods_cross_midnight():
    p = [{"start": "22:00", "end": "07:00", "pct": 0, "days": "every"},
         {"start": "09:00", "end": "17:00", "pct": 80, "days": "weekdays"}]
    assert brightness.period_percent(p, 23 * 60, 0) == 0
    assert brightness.period_percent(p, 3 * 60, 2) == 0
    assert brightness.period_percent(p, 10 * 60, 1) == 80
    assert brightness.period_percent(p, 10 * 60, 6) is None       # Sunday
    assert brightness.parse_hhmm("8.30") == 510 and brightness.parse_hhmm("25:00") == -1


def test_durations():
    assert timers.parse_duration("5") == 300
    assert timers.parse_duration("4:30") == 270
    assert timers.parse_duration("1:00:00") == 3600
    assert timers.parse_duration("abc") == 0
    assert timers.fmt_clock(3661) == "1:01:01"


def test_migrate_never_imports_secrets():
    old = {"Clock_Format": "%l:%M %p", "Clock_Display_Time": "7000", "Clock_Font": "Polices/PIXEL_Retro Gaming.ttf",
           "Clock_Font_Size": "18", "Clock_Font_Pattern": "PatternSpiral.gif", "Wifi_psk": "secret", "Wifi_ssid": "home",
           "OpenWeather_ID": "key123", "Gif_Cat_1": "disabled", "Gif_Cat_7": "Pinball_Short",
           **{"Panel_Brightness_%d" % h: "20" for h in range(24)}}
    s = migrate.convert(old)
    assert s["gif_categories"] == ["Pinball_Short"] and s["clock_format"] == "%l:%M %p"
    # 2.5.0: the old hour-by-hour levels, the clock's pattern, position and seconds are not brought over
    assert not any(k in s for k in ("hourly_brightness", "schedule_on", "clock_secs", "clock_pattern", "clock_fill", "dark_on"))
    night = migrate.convert(dict(old, **{"Panel_Brightness_%d" % h: "0" for h in (23, 0, 1, 2, 3, 4, 5, 6)}))
    assert (night["dark_on"], night["dark_from"], night["dark_to"]) == (True, "23:00", "07:00")
    flat = json.dumps(s)
    assert "secret" not in flat and "key123" not in flat and "home" not in flat


def test_settings_public_hides_secrets(tmp_path):
    s = Settings(str(tmp_path / "s.json"))
    s.update({"openweather_key": "abc", "trains_key": "xyz"})
    pub = s.public()
    for k in SECRET_KEYS:
        assert pub[k] in ("(set)", "(not set)")
    assert Settings(str(tmp_path / "s.json"))["openweather_key"] == "abc"


def test_scoreboard_top5(tmp_path):
    sb = scoreboard.Scoreboard(str(tmp_path / "scores.json"))
    for i in range(7):
        sb.add("P%d" % i, "Medieval Madness", 1000 * (i + 1))
    top = sb.top("medieval madness")
    assert [e["score"] for e in top] == [7000, 6000, 5000, 4000, 3000]
    assert sb.add("ZZZ", "Medieval Madness", 10) == 0
    sb.new_game(2, 3, "MM", ["AB", ""])
    sb.set_score(0, 9000); sb.next_player(); sb.next_player()
    assert sb.state()["ball"] == 2
    sb.end_game(True)
    assert sb.state()["over"] and sb.state()["made"][0]


def test_versions():
    assert updates.cmp_version("1.10.0", "1.9.9") == 1
    assert updates.cmp_version("1.0", "1.0.0") == 0
    assert updates.days_until(None) is None
    import datetime
    assert updates.days_until("2026-12-25", datetime.date(2026, 12, 14)) == 11


def test_safe_extract_refuses_escape(tmp_path):
    bad = tmp_path / "bad.tar.gz"
    f = tmp_path / "x.txt"; f.write_text("x")
    with tarfile.open(bad, "w:gz") as t:
        t.add(f, arcname="../evil.txt")
    with pytest.raises(ValueError):
        updates.safe_extract(str(bad), str(tmp_path / "out"))


def test_gfx_place_and_colours():
    assert gfx.place(128, 32, 20, 10, 4) == (54, 11)
    assert gfx.place(128, 32, 20, 10, 8) == (108, 22)
    assert gfx.hex_rgb("#ff8000") == (255, 128, 0)
    assert gfx.hex_rgb("255,255,0") == (255, 255, 0)


def test_builtin_fonts_are_open_licence():
    for f in fonts.list_fonts("/nonexistent"):
        assert f.startswith("builtin:")
        base = f[8:].split("-")[0].lower()
        assert any(base.startswith(n) for n in ("pressstart2p", "silkscreen", "vt323"))


# ---------------- 2.2.0: request limits for the built-in feeds ----------------
def _live(tmp_path, monkeypatch=None):
    from rpi2dmd_plus import live

    class S(dict):
        pass
    s = S(feat_weather=True, feat_news=True, feat_football=True, feat_stocks=True, builtin_on=True, feat_countdown=False)

    class Log:
        def add(self, *_):
            pass
    L = live.Live(s, Log(), str(tmp_path / "feeds-cache.json"))
    L.asked = []

    def fake(page):
        L.asked.append(page)
        L.data[page] = {"n": len(L.asked)}
        return True
    L.fetch = fake
    return L


def test_feed_sources_are_never_asked_too_often(tmp_path):
    L = _live(tmp_path)
    t = 1_800_000_000.0
    assert L.poll("weather", t) is True
    # changing a setting again and again asks for a refetch each time, but the gap holds
    for i in range(50):
        L.refetch_soon(["weather"])
        assert L.poll("weather", t + 1 + i) is False
    assert L.asked == ["weather"] and L.data["weather"] == {"n": 1}          # the saved data is still there to show
    assert "saved data" in L.err["weather"]
    assert L.poll("weather", t + L.GAP["weather"] + 1) is True


def test_daily_allowance_then_saved_data_until_tomorrow(tmp_path):
    L = _live(tmp_path)
    t = 1_800_000_000.0
    day = 86400
    t -= t % day
    t += 3600
    n = 0
    for i in range(2000):                      # hammer it for 20 hours, far faster than any setting allows
        if L.poll("news", t + i * 36):
            n += 1
    assert n == L.DAY["news"] and "requests are used" in L.err["news"]        # the gap slowed it, then the day's allowance stopped it
    L.GAP = dict(L.GAP, weather=1)                                             # and with no gap at all, the day's allowance still holds
    n = 0
    for i in range(2000):
        if L.poll("weather", t + i * 36):
            n += 1
    assert n == L.DAY["weather"] and "requests are used" in L.err["weather"] and "weather" in L.data
    assert L.poll("weather", t + 2 * day) is True                               # a new day, a new allowance


def test_limits_and_data_survive_a_restart(tmp_path):
    L = _live(tmp_path)
    t = 1_800_000_000.0
    L.poll("news", t)
    L2 = _live(tmp_path)
    assert L2.data["news"] == {"n": 1} and L2.poll("news", t + 10) is False and L2.asked == []


def test_only_the_changed_feed_is_asked_again(tmp_path):
    L = _live(tmp_path)
    L.next = {p: 999 for p in L.PAGES}
    L.refetch_soon(["news"])
    assert L.next["news"] == 0 and L.next["weather"] == 999 and L.next["stocks"] == 999


def test_old_folder_choice_is_converted(tmp_path):
    import json, os
    from rpi2dmd_plus.app import App
    st = tmp_path / "state"
    os.makedirs(st)
    for f in ("Halloween", "Pinball"):
        os.makedirs(tmp_path / "media" / "gif" / f)
        from PIL import Image
        Image.new("RGB", (8, 8)).save(str(tmp_path / "media" / "gif" / f / "A.gif"))
    (st / "settings.json").write_text(json.dumps({"gif_categories": ["Pinball"]}))
    a = App(str(st), str(tmp_path / "media"), simulate=True)
    assert a.settings["gif_categories"] == [] and a.settings["gif_off"] == ["Halloween"]
