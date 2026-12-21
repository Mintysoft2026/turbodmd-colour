"""2.6.0: the Updates page (four short lines, one Revert button that puts the earlier settings
back), Dark period as its own page, Send as DMD or Vestaboard, and no more message service on
port 7000. Every part is tried on a brand-new board and on a board carrying the settings file
that the published 2.5.0 wrote (tests/data/settings-saved-by-2.5.0.json)."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest

from rpi2dmd_plus import VERSION, note, screens, system, updates
from rpi2dmd_plus.app import App
from rpi2dmd_plus.messages import MessageScreen
from rpi2dmd_plus.settings import Settings
from rpi2dmd_plus.web.server import WebServer
from test_v23 import get, post

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
SAVED_BY_2_5_0 = os.path.join(HERE, "data", "settings-saved-by-2.5.0.json")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import feed_notes  # noqa: E402

ALL_PAGES = ["/", "/what", "/message", "/message/scheduled", "/settings", "/settings/splash", "/settings/tests", "/settings/system",
             "/display", "/display/clock", "/display/dark", "/feeds", "/feeds/builtin", "/feeds/setup", "/display/order",
             "/feeds/connection", "/feeds/source?src=m", "/files", "/files/add", "/files/folders", "/files/fonts", "/wifi",
             "/updates", "/diag", "/info", "/mintyserver"]


def free_port():
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    return port


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.5.0"])
def board(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    (d / "media").mkdir(parents=True)
    if request.param:
        shutil.copy(SAVED_BY_2_5_0, str(d / "settings.json"))
        (d / "scheduled.json").write_text(json.dumps([{"id": "546236b7b2", "text": "HAPPY BIRTHDAY", "font": "arcade", "size": "medium",
                                                       "colour": "red", "hold_s": 600, "at": time.time() + 86400}]))
    app = App(str(d), str(d / "media"), simulate=True, root=str(tmp_path / "opt"))
    port = free_port()
    WebServer(app, port).start()
    time.sleep(0.15)
    return app, "http://127.0.0.1:%d" % port, request.param


def page(base, path):
    code, body = get(base + path)
    assert code == 200, path
    return body.decode()


def password(up):
    return "pauls-own-pass" if up else "turbodmd"


@pytest.fixture(autouse=True)
def sign_in_with_the_boards_password(request, monkeypatch):
    """The upgraded board has its own password; the helpers from the older tests send the starting one."""
    import base64
    import urllib.request
    real = urllib.request.Request
    if "upgraded" in request.node.name:
        import test_v23
        orig = test_v23.get

        def get2(url, data=None):
            r = real(url, data=data)
            r.add_header("Authorization", "Basic " + base64.b64encode(b"admin:pauls-own-pass").decode())
            try:
                with urllib.request.urlopen(r) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        monkeypatch.setattr(test_v23, "get", get2)
        monkeypatch.setitem(globals(), "get", get2)
        monkeypatch.setitem(globals(), "post", lambda base, path, **form: get2(base + path, data=__import__("urllib.parse").parse.urlencode(form).encode()))


# ---------------- every page, and what an upgrade keeps ----------------
def test_every_page_opens_and_fits_the_rules(board):
    app, base, _up = board
    for p in ALL_PAGES:
        code, body = get(base + p)
        assert code == 200 and b"Something went wrong" not in body, p
        assert b"TurboDMD Colour v2.7.0" in body and b"Local API" not in body and b"7000" not in body, p


def test_upgrade_keeps_settings_and_drops_the_key(board):
    app, _base, up = board
    s = app.settings
    assert s["schema"] == 7 and s["written_by"] == VERSION and "api_key" not in s.snapshot()
    assert s["note_text_colour"] == "#fff0c8" and screens.NoteScreen(app, [], 100, note.blank()).text_rgb == (255, 240, 200)
    state = os.path.dirname(s.path)
    if not up:
        assert s["msg_as"] == "dmd" and s["hold_min"] == 10 and s["flip_effect"] is True
        return
    # what Paul had set under 2.5.0 is as he left it
    assert (s["brightness"], s["dark_on"], s["dark_from"], s["dark_to"]) == (70, True, "23:00", "07:30")
    assert (s["msg_font"], s["msg_size"], s["msg_colour"], s["msg_hold_n"], s["msg_hold_unit"]) == ("terminal", "large", "purple", 2, "hours")
    assert s["admin_password"] == "pauls-own-pass" and s["openweather_key"] == "OW-KEY-9" and s["feat_weather"] is True
    assert s["clock_colour"] == "red" and s["feed_items_off"] == ["m:lexus.odometer"] and s["gif_off"] == ["Halloween"]
    assert s["flip_effect"] is False and s["tile_grey"] == 30 and s["hinge"] is True     # kept, with no page to change them
    assert s["hold_min"] == 10                                                           # 0 ("for ever") is not on the new list
    # the file 2.5.0 wrote is kept twice: for Revert, and as the layout changed
    before = json.load(open(SAVED_BY_2_5_0))
    assert json.load(open(os.path.join(state, "settings.before-%s.json" % VERSION))) == before
    assert json.load(open(os.path.join(state, "settings.before-schema-7.json"))) == before
    assert len(app.scheduled.list()) == 1 and app.scheduled.list()[0]["text"] == "HAPPY BIRTHDAY"
    # starting again does not take a second copy over the first
    s.update({"brightness": 40})
    s2 = Settings(s.path)
    assert s2["brightness"] == 40 and json.load(open(os.path.join(state, "settings.before-%s.json" % VERSION))) == before


def test_nothing_listens_on_port_7000_any_more(board):
    app, _base, _up = board
    assert not hasattr(app, "api") and not os.path.exists(os.path.join(ROOT, "rpi2dmd_plus", "localapi.py"))
    app2 = App(os.path.dirname(app.settings.path), app.media_dir, simulate=True, web_port=free_port(), api_port=free_port())
    assert not hasattr(app2, "api")                      # an old start command that still names the port is harmless
    diag = page(_base, "/diag")
    assert "Local API" not in diag and "api_key" not in page(_base, "/config.txt")


# ---------------- Updates ----------------
def offer(app, notes, version="9.9.9"):
    app.updater.latest = {"product": "turbodmd-colour", "version": version, "date": "2027-01-05", "notes": notes,
                          "package": "http://127.0.0.1:1/x.tar.gz", "auto_install_after": "2027-02-04"}


def with_previous(app, tmp_path, prev="2.5.0"):
    for v in (prev, VERSION):
        os.makedirs(str(tmp_path / "opt" / "versions" / v), exist_ok=True)
    cur = str(tmp_path / "opt" / "current")
    if os.path.lexists(cur):
        os.remove(cur)
    os.symlink(os.path.join("versions", VERSION), cur)
    app.updater.previous = prev
    app.updater._save_state(previous=prev)


def test_summary_is_four_short_lines():
    notes = open(os.path.join(ROOT, "release-notes", "v%s.md" % VERSION)).read()
    feed = feed_notes.summary(notes)
    lines = feed.split("\n")
    assert 1 <= len([ln for ln in lines if ln != "and other changes"]) <= 4 and all(len(ln) <= 48 for ln in lines)
    six = "## Summary\n" + "".join("- Changes to thing %d\n" % i for i in range(6)) + "\n## More\n- A long story.\n"
    assert feed_notes.summary(six).split("\n") == ["Changes to thing %d" % i for i in range(4)] + ["and other changes"]
    assert feed_notes.summary("## Summary\n- Changes to the clock\n- **Changes** to colours.\n") == "Changes to the clock\nChanges to colours"
    assert feed_notes.summary("## Summary\n- One\n\nand other changes\n\n## X\n- y\n") == "One\nand other changes"
    # the board never shows more than four, whatever the feed says
    assert updates.summary_lines(feed_notes.summary(six)) == (["Changes to thing %d" % i for i in range(4)], True)
    assert updates.summary_lines("a\nb\nc\nd\ne\nf") == (["a", "b", "c", "d"], True)
    assert updates.summary_lines("- a\n- b") == (["a", "b"], False) and updates.summary_lines("") == ([], False)
    old = "Clock page. Tap Clock on the Display tab and a great deal more besides; Dark period; Every drop-down shows a down arrow; Four; Five"
    got, more = updates.summary_lines(old)                      # a feed written before 2.6.0
    assert len(got) == 4 and more and all(len(g) <= 60 for g in got)


def test_updates_page(board, tmp_path):
    app, base, _up = board
    body = page(base, "/updates")
    assert "This board runs version <b>2.7.0</b>" in body and "<h1>" not in body and "class=one" in body
    for gone in ("Where updates come from", "Raspberry Pi OS", "Update address", "Install updates automatically", "Installed here",
                 "Go back to an earlier version", "Or download", "on trial", "<pre>", "Switch back", "Revert", "<fieldset"):
        assert gone not in body, gone
    assert body.count("<button") == 1 and "<button class=send name=a value=check>Check for updates</button>" in body
    offer(app, "Changes to the clock\nChanges to colour picking\nChanges to messages\nChanges to fonts\nand other changes")
    with_previous(app, tmp_path)
    body = page(base, "/updates")
    assert "Version <b>9.9.9</b> is available" in body and body.count("<li>") == 4
    assert "<li>Changes to the clock</li>" in body and "<div class=umore>and other changes</div>" in body
    assert "<button class=wide name=a value=rollback>Revert to version 2.5.0</button>" in body
    assert "<button class=send name=a value=install>Install version 9.9.9</button>" in body and body.count("<button") == 2
    assert body.index("Revert to version") < body.index("class=actbar")
    for gone in ("installs by itself", "released", "Check for updates"):
        assert gone not in body, gone
    offer(app, "Changes to the clock\nChanges to messages")
    body = page(base, "/updates")
    assert body.count("<li>") == 2 and "and other changes" not in body
    offer(app, "<script>alert(1)</script>")
    assert "<script>alert" not in page(base, "/updates")
    offer(app, "nothing new", version=VERSION)
    body = page(base, "/updates")
    assert "You have the latest version" in body and "<li>" not in body and "Check for updates" in body
    # the settings the panel took away are still what the board uses
    assert app.settings["auto_update"] is True and app.settings["update_url"].endswith("/turbodmd-colour/latest.json")
    post(base, "/updates", a="save", url="http://evil.example/latest.json")
    assert app.settings["auto_update"] is True and app.settings["update_url"].endswith("/turbodmd-colour/latest.json")
    post(base, "/updates", a="older", ver="1.0.0")
    assert not app.updater.busy


def test_revert_puts_the_earlier_settings_back(board, tmp_path, monkeypatch):
    app, base, up = board
    s = app.settings
    restarts = []
    monkeypatch.setattr(app.updater, "restart", lambda: restarts.append(1))
    with_previous(app, tmp_path)
    state = os.path.dirname(s.path)
    snap = os.path.join(state, "settings.before-%s.json" % VERSION)
    s.update({"brightness": 30, "msg_as": "vesta", "admin_password": "changed-after-update", "timezone": "Europe/Paris"})
    # (the page is behind the new password now, so ask the updater itself)
    assert app.updater.switch_back() and restarts == [1]
    assert os.path.realpath(str(tmp_path / "opt" / "current")).endswith(os.path.join("versions", "2.5.0"))
    now = json.load(open(s.path))
    if up:
        before = json.load(open(SAVED_BY_2_5_0))
        assert os.path.exists(snap)
        # exactly the file 2.5.0 wrote, but for what you need to reach the board and the version not to bring back
        for k in before:
            if k not in updates.KEEP_ON_REVERT + ("skip_version",):
                assert now[k] == before[k], k
        assert now["schema"] == 5 and now["api_key"] == "PAULS-KEY-123" and now["brightness"] == 70 and "msg_as" not in now and "written_by" not in now
    else:
        assert not os.path.exists(snap)                   # a new board has no earlier settings: they stay as they are
        assert now["brightness"] == 30
    assert now["admin_password"] == "changed-after-update" and now["timezone"] == "Europe/Paris" and now["skip_version"] == VERSION
    # nothing the running app does before it restarts can write the newer settings over them
    s.update({"brightness": 99})
    assert json.load(open(s.path))["brightness"] == (now["brightness"] if up else 99)


def test_revert_button_on_the_page(board, tmp_path, monkeypatch):
    app, base, _up = board
    restarts = []
    monkeypatch.setattr(app.updater, "restart", lambda: restarts.append(1))
    code, _ = post(base, "/updates", a="rollback")        # nothing to go back to: nothing happens
    assert restarts == []
    with_previous(app, tmp_path)
    code, body = post(base, "/updates", a="rollback")
    assert code == 200 and b"Going back to version 2.5.0" in body and restarts == [1]


def test_a_version_that_fails_its_trial_gets_the_earlier_settings_too(board, tmp_path):
    """deploy/guard.sh, with its folders pointed at a test folder."""
    app, _base, up = board
    s = app.settings
    state = os.path.dirname(s.path)
    with_previous(app, tmp_path)
    s.update({"brightness": 30})
    with open(os.path.join(state, "trial"), "w") as f:
        f.write("version=%s\nprevious=2.5.0\nstarts=1\nat=1\n" % VERSION)
    script = open(os.path.join(ROOT, "deploy", "guard.sh")).read()
    script = script.replace("STATE=/var/lib/rpi2dmd-plus", "STATE=" + state).replace("ROOT=/opt/rpi2dmd-plus", "ROOT=" + str(tmp_path / "opt"))
    g = tmp_path / "guard.sh"
    g.write_text(script)
    assert subprocess.run(["bash", str(g)]).returncode == 0
    assert os.path.realpath(str(tmp_path / "opt" / "current")).endswith(os.path.join("versions", "2.5.0"))
    now = json.load(open(s.path))
    assert now["skip_version"] == VERSION and not os.path.exists(os.path.join(state, "trial"))
    assert now["brightness"] == (70 if up else 30) and now["schema"] == (5 if up else 7)


def test_older_settings_are_not_copied_when_a_newer_version_left_them(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"schema": 99, "written_by": "9.9.9", "brightness": 12}))
    s = Settings(str(p))
    assert s["brightness"] == 12 and not (tmp_path / ("settings.before-%s.json" % VERSION)).exists()


# ---------------- Display: Dark period ----------------
def test_dark_period_has_its_own_page(board):
    app, base, up = board
    s = app.settings
    body = page(base, "/display")
    assert body.index("<b>Brightness</b>") < body.index("href=/display/dark") < body.index("href=/display/clock") < body.index("href=/display/order")
    assert ("<span>23:00 to 07:30</span>" if up else "<span>Off</span>") in body
    for gone in ("Messages (Vestaboard", "Local API key", "Flap flips", "Tile grey", "Hinge lines", "note_text_colour", "id=dk", "port 7000",
                 "Show a test message"):
        assert gone not in body, gone
    dark = page(base, "/display/dark")
    assert "class=one" in dark and 'href=/display>&lsaquo; Display' in dark and ("id=dk checked" in dark) is up
    assert dark.count("<button") == 1 and "<div class=actbar><button class=send>Save</button></div>" in dark
    if up:
        assert '<option value="23:00" selected>' in dark and '<option value="07:30" selected>' in dark
    code, _ = post(base, "/display/dark", dark_on="1", dark_from="22:00", dark_to="06:30")
    assert (s["dark_on"], s["dark_from"], s["dark_to"]) == (True, "22:00", "06:30")
    assert "<span>22:00 to 06:30</span>" in page(base, "/display")
    post(base, "/display/dark", dark_from="22:00", dark_to="06:30")
    assert s["dark_on"] is False and "<span>Off</span>" in page(base, "/display")


# ---------------- Send a message: as DMD or as Vestaboard ----------------
def test_send_page_offers_dmd_or_vestaboard(board):
    app, base, up = board
    body = page(base, "/message")
    assert "<span>Send as</span>" in body and body.index("Send as") < body.index("<span>Font</span>")
    assert "<input type=radio name=as value=dmd checked> DMD" in body and "<input type=radio name=as value=vesta> Vestaboard" in body
    assert "<b>Virtual flip flaps</b>" in body and "<span>Transition</span>" in body and "<span>Show a message for</span>" in body
    names = [n for n in ("Column", "Reverse column", "Edges to centre", "Row", "Diagonal", "Random")]
    part = body.split('<select name="strategy"')[1].split("</select>")[0]
    assert [x.split("<")[0] for x in part.split(">")[2::2]][:6] == names and part.count("<option") == 6
    mins = body.split('<select name="vmin"')[1].split("</select>")[0]
    assert mins.count("<option") == 10 and ">1 minute<" in mins and ">45 minutes<" in mins and "hour" not in mins and "Until" not in mins
    assert '<option value="10" selected>10 minutes</option>' in mins
    assert ("name=flap value=1 checked" in body) is (not up)        # the upgraded board had flap flips switched off
    assert body.count("class=send") == 2 and "class=one" in body


def test_send_as_vestaboard(board):
    app, base, _up = board
    s, e = app.settings, app.engine
    code, _ = post(base, "/message/send", text="hello world", **{"as": "vesta"}, flap="1", strategy="diagonal", vmin="5", when="now",
                   font="arcade", size="medium", colour="red", hold_n="30", hold_unit="forever")
    assert e.note_mode and isinstance(e.note_screen, screens.NoteScreen)
    assert note.board_text(e.board) == "HELLO WORLD" and e.note_screen.text_rgb == (255, 240, 200)
    assert e.note_screen.frames and e.note_screen.step_ms == int(s["flap_ms"])           # flap flips play
    assert 295 <= e.hold_until - time.time() <= 300
    assert (s["msg_as"], s["flip_effect"], s["msg_strategy"], s["hold_min"]) == ("vesta", True, "diagonal", 5)
    body = page(base, "/message")                                    # the page comes back as it was left
    assert "name=as value=vesta checked" in body and '<option value="diagonal" selected>' in body and '<option value="5" selected>5 minutes' in body
    assert "<button>Remove message now</button>" in page(base, "/")
    # without flap flips the tiles change group by group, in the transition chosen
    post(base, "/message/send", text="A|B|C", **{"as": "vesta"}, strategy="row", vmin="1", when="now")
    assert s["flip_effect"] is False and e.note_screen.frames and len(e.note_screen.frames) == 3 and note.board_text(e.board) == "A / B / C"
    # a transition that is not one of the Vestaboard's own six is not taken
    post(base, "/message/send", text="X", **{"as": "vesta"}, strategy="rain", vmin="1", when="now")
    assert s["msg_strategy"] == "column"
    # more than three rows of fifteen is not sent
    before = [list(r) for r in e.board]
    post(base, "/message/send", text="ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN ELEVEN", **{"as": "vesta"}, vmin="1", when="now")
    post(base, "/message/send", text="A" * 46, **{"as": "vesta"}, vmin="1", when="now")
    assert e.board == before
    post(base, "/message/send", text="A" * 45, **{"as": "vesta"}, vmin="1", when="now")
    assert note.board_text(e.board).replace(" / ", "") == "A" * 45
    assert note.fits("a|b|c") and not note.fits("a|b|c|d") and note.fits("") and note.fits("FIFTEEN LETTERS FIFTEEN LETTERS FIFTEEN LETTERS")


def test_send_as_dmd_is_as_before(board):
    app, base, _up = board
    s, e = app.settings, app.engine
    post(base, "/message/send", text="Hello", **{"as": "dmd"}, font="silkscreen", size="small", colour="green", hold_n="2", hold_unit="hours",
         when="now", flap="1", strategy="row", vmin="5")
    assert isinstance(e.note_screen, MessageScreen) and 7195 <= e.hold_until - time.time() <= 7200
    assert (s["msg_as"], s["msg_font"], s["msg_size"], s["msg_colour"]) == ("dmd", "silkscreen", "small", "green")
    post(base, "/message/send", text="No choice sent", font="arcade", size="medium", colour="white", hold_n="1", hold_unit="minutes", when="now")
    assert isinstance(e.note_screen, MessageScreen)                   # a form without "Send as" is a DMD message
    # a Vestaboard message straight after a DMD one starts from blank tiles
    post(base, "/message/send", text="HI", **{"as": "vesta"}, flap="1", strategy="column", vmin="1", when="now")
    assert isinstance(e.note_screen, screens.NoteScreen)


def test_vestaboard_preview_is_the_grid(board):
    import io
    from PIL import Image
    app, base, _up = board
    code, png = get(base + "/message/preview.png?as=vesta&t=HI")
    img = Image.open(io.BytesIO(png)).convert("RGB")
    assert code == 200 and img.size == (app.size[0] * 4, app.size[1] * 4)
    want = note.render(note.text_to_board("HI"), app.size, (255, 240, 200), int(app.settings["tile_grey"]), bool(app.settings["hinge"]))
    assert img.resize(app.size, Image.NEAREST).tobytes() == want.tobytes()
    cols = {c for _n, c in img.getcolors(1 << 16)}
    assert (255, 240, 200) in cols and (int(app.settings["tile_grey"]),) * 3 in cols
    code, png2 = get(base + "/message/preview.png?t=HI&f=arcade&z=medium&c=white")
    assert png2 != png


def test_vestaboard_message_can_be_scheduled(board):
    app, base, up = board
    e = app.engine
    n = len(app.scheduled.list())
    post(base, "/message/send", text="DINNER", **{"as": "vesta"}, flap="1", strategy="edges-to-center", vmin="15", when="in", in_n="2", in_unit="hours")
    items = app.scheduled.list()
    assert len(items) == n + 1
    it = [i for i in items if i["text"] == "DINNER"][0]
    assert (it["as"], it["flap"], it["strategy"], it["hold_s"]) == ("vesta", True, "edges-to-center", 900)
    lst = page(base, "/message/scheduled")
    assert "as=vesta" in lst and "for 15 minutes" in lst
    edit = page(base, "/message?edit=" + it["id"])
    assert "name=as value=vesta checked" in edit and '<option value="edges-to-center" selected>' in edit and '<option value="15" selected>' in edit
    assert ">DINNER</textarea>" in edit
    app.scheduled.service(now=it["at"] + 1)
    assert isinstance(e.note_screen, screens.NoteScreen) and note.board_text(e.board) == "DINNER"
    assert 895 <= e.hold_until - time.time() <= 900
    if up:                                # the message 2.5.0 left waiting is still an ordinary one
        old = [i for i in app.scheduled.list() if i["text"] == "HAPPY BIRTHDAY"][0]
        assert "as" not in old
        app.scheduled.service(now=old["at"] + 1)
        assert isinstance(e.note_screen, MessageScreen)


def test_home_assistant_messages_still_use_the_grid(board):
    app, _base, _up = board
    app.settings.update({"flip_effect": True, "hold_min": 3})
    app.command("message", "HELLO HA", "Home Assistant")
    assert isinstance(app.engine.note_screen, screens.NoteScreen) and note.board_text(app.engine.board) == "HELLO HA"
    assert 175 <= app.engine.hold_until - time.time() <= 180
