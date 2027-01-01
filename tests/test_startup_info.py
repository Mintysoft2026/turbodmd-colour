"""The information after the logo at start-up (after 2.22.0): the .local address is there, as bright as the IP address."""
import types

import pytest
from PIL import Image

from rpi2dmd_plus import gfx, screens
from rpi2dmd_plus.fonts import draw_text


class S(dict):
    def __missing__(self, k):
        from rpi2dmd_plus.settings import DEFAULTS
        return DEFAULTS[k]


def shown(host, size=(128, 32)):
    app = types.SimpleNamespace(settings=S(hostname=host), ip="192.168.100.100", size=size, media_dir=None)
    return screens.IpScreen(app).frame(0)


def line(text, y, colour):
    im = Image.new("RGB", (128, 32))
    draw_text(im, text, 0, y, colour, align=1)
    return im.crop((0, y, 128, y + 8)).tobytes()


@pytest.mark.parametrize("host,text", [("turbodmd-colour", "turbodmd-colour.local"), ("", "turbodmd-colour.local"),
                                       ("gamesroom", "gamesroom.local"), ("turbodmd-colour-two", "turbodmd-colour-two")])
def test_address_is_as_bright_as_the_ip(host, text):
    im = shown(host)
    assert im.crop((0, 23, 128, 31)).tobytes() == line(text, 23, gfx.WHITE)
    assert im.crop((0, 12, 128, 20)).tobytes() == line("192.168.100.100", 12, gfx.WHITE)


@pytest.mark.parametrize("version,fits", [("2.22.0", True), ("2.22.10", True), ("2.9.1", True), ("10.22.10.5", False)])
def test_version_beside_the_name(version, fits):
    im = Image.new("RGB", (128, 32))
    screens.draw_named_version(im, "TURBODMD COLOUR", version, 1, gfx.ORANGE)
    alone = Image.new("RGB", (128, 32))
    draw_text(alone, "TURBODMD COLOUR", 0, 1, gfx.ORANGE, align=1)
    assert (im.tobytes() != alone.tobytes()) == fits
    wide = Image.new("RGB", (200, 32))                # nothing may be cut off: the same number of lights as with plenty of room
    screens.draw_named_version(wide, "TURBODMD COLOUR", version, 1, gfx.ORANGE)
    lit = lambda i: sum(1 for p in zip(*[iter(i.tobytes())] * 3) if p != (0, 0, 0))
    assert not fits or lit(im) == lit(wide)
    left, _, right, _ = im.getbbox()
    assert abs(left - (128 - right)) <= 2


def test_a_narrow_panel_does_not_crash():
    shown("turbodmd-colour", (64, 32))
