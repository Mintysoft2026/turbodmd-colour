"""Next release after 2.21.0: the Firmware update page says "Also includes all earlier updates" when a board has missed
more than one release, and only then. The newest version is the only one offered or installed. Tried on a brand-new
board and on a board carrying the settings file that the published 2.18.0 wrote."""
import json

import pytest

from rpi2dmd_plus import VERSION, updates
from test_v220 import b  # noqa: F401  (new and upgraded board)

LINE = "Also includes all earlier updates"


def rel(v, **more):
    return dict({"product": "turbodmd-colour", "version": v, "package": "https://example.org/%s.tar.gz" % v, "notes": "Changes to the clock"}, **more)


@pytest.mark.parametrize("previous,earlier", [
    ([VERSION, "2.18.0"], False),                      # one release behind
    (["9.8.0", VERSION, "2.18.0"], True),              # two behind
    (["9.8.0", "9.7.0"], True),                        # so far behind that its own version is no longer listed
    (["2.18.0", "2.17.0"], False),                     # numbers were skipped, but nothing came out in between
    ([], False), (None, False)])
def test_line_only_when_more_than_one_was_missed(b, previous, earlier):  # noqa: F811
    u = b.app.updater
    u.check = lambda: True
    u.latest = rel("9.9.0", previous=previous and [rel(v) for v in previous])
    d = json.loads(b.page("/api/firmware"))
    assert (d["available"], d["earlier"]) == ("9.9.0", earlier)
    assert 'if(d.earlier)box.appendChild(el("div","umore","%s"))' % LINE in b.page("/updates")


def test_nothing_to_say_when_up_to_date_or_for_another_product(b):  # noqa: F811
    u = b.app.updater
    u.check = lambda: True
    assert u.missed_earlier() is False                                   # not looked yet
    u.latest = rel(VERSION, previous=[rel("2.18.0")])
    assert json.loads(b.page("/api/firmware"))["earlier"] is False
    u.latest = rel("9.9.0", previous=[rel("9.8.0", product="turbodmd")])
    assert json.loads(b.page("/api/firmware"))["earlier"] is False


def test_update_now_installs_only_the_newest(b, monkeypatch):  # noqa: F811
    got = []
    monkeypatch.setattr(updates.Updater, "install", lambda self, r: got.append(r["version"]))
    b.app.updater.latest = rel("9.9.0", previous=[rel("9.8.0"), rel("9.7.0"), rel(VERSION)])
    b.post("/updates", a="install")
    assert got == ["9.9.0"]
