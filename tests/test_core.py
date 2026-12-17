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
    assert s["clock_secs"] == 7.0 and s["clock_size"] == 18 and s["gif_categories"] == ["Pinball_Short"]
    assert s["hourly_brightness"] == [20] * 24
    flat = json.dumps(s)
    assert "secret" not in flat and "key123" not in flat and "home" not in flat


def test_settings_public_hides_secrets(tmp_path):
    s = Settings(str(tmp_path / "s.json"))
    s.update({"api_key": "abc", "trains_key": "xyz"})
    pub = s.public()
    for k in SECRET_KEYS:
        assert pub[k] in ("(set)", "(not set)")
    assert Settings(str(tmp_path / "s.json"))["api_key"] == "abc"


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
