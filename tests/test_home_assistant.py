"""Home Assistant extras added in 1.1.0: screen text, pictures, the Panel light, the
animation list and the discovery messages."""
import io
import json
import time

import pytest
from PIL import Image

from rpi2dmd_plus import screens
from rpi2dmd_plus.app import App


@pytest.fixture
def app(tmp_path):
    a = App(str(tmp_path / "state"), str(tmp_path / "media"), simulate=True)
    return a


@pytest.mark.parametrize("text,lines", [
    ("Hello", 1), ("Washing machine has finished", 2),
    ("The front door has been open for ten minutes", 2),
    ("The front door has been open for ten minutes, please go and close it now", 3)])
def test_screen_text_fits(app, text, lines):
    sc = screens.FreeTextScreen(app, text)
    assert sc.scroll is None and len(sc.lines) == lines
    img = sc.frame(0)
    assert img.size == app.size and img.getbbox() is not None


def test_screen_text_keeps_case_and_breaks(app):
    sc = screens.FreeTextScreen(app, "Top|bottom")
    assert sc.lines == ["Top", "bottom"]


def test_screen_text_too_long_scrolls(app):
    sc = screens.FreeTextScreen(app, "word " * 60)
    assert sc.scroll is not None
    assert sc.frame(500).size == app.size


def test_text_command_shows_it(app):
    app.command("text", "Dinner is ready", source="test")
    assert app.engine.note_mode and isinstance(app.engine.note_screen, screens.FreeTextScreen)


def test_picture_bytes(app):
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (0, 200, 0)).save(buf, "PNG")
    app.show_picture(buf.getvalue(), source="test")
    for _ in range(50):
        if isinstance(app.engine.note_screen, screens.PictureScreen):
            break
        time.sleep(0.05)
    sc = app.engine.note_screen
    assert isinstance(sc, screens.PictureScreen)
    img = sc.frame(0)
    assert img.size == app.size and img.getpixel((64, 16)) == (0, 200, 0) and img.getpixel((0, 0)) == (0, 0, 0)


def test_picture_rejects_rubbish(app):
    app.show_picture(b"not a picture", source="test")
    app.show_picture("file:///etc/passwd", source="test")
    time.sleep(0.3)
    assert not isinstance(app.engine.note_screen, screens.PictureScreen)


def test_panel_light(app):
    app.settings.update({"brightness": 60, "schedule_on": False})
    app.command("panel", json.dumps({"state": "OFF"}))
    assert app.settings["brightness"] == 0
    app.command("panel", json.dumps({"state": "ON"}))
    assert app.settings["brightness"] == 60
    app.command("panel", json.dumps({"state": "ON", "brightness": 25, "color": {"r": 0, "g": 128, "b": 255}}))
    assert app.settings["brightness"] == 25 and app.settings["colour"] == "#0080ff"
    assert app.settings["colour_mode"] == "one"


class FakeClient:
    def __init__(self):
        self.sent = {}

    def publish(self, topic, payload, retain=False, **kw):
        self.sent[topic] = payload


def test_discovery(app):
    c = FakeClient()
    app.mqtt._discovery(c)
    cfgs = {t: json.loads(p) for t, p in c.sent.items() if p}
    removed = [t for t, p in c.sent.items() if not p]
    assert any("/colour_light/" in t for t in removed) and any("/f_scoreboard/" in t for t in removed)
    for t, p in cfgs.items():
        assert "obj_id" not in p and p["def_ent_id"].startswith(t.split("/")[1] + ".turbodmd_"), t
    names = {p["name"] for p in cfgs.values()}
    assert {"Screen text", "Picture (link)", "Panel", "Play animation"} <= names
    assert "Scoreboard" not in names
    anim = next(p for p in cfgs.values() if p["name"] == "Play animation")
    assert anim["ops"][0] == "Random animation"
