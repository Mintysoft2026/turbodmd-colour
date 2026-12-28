"""2.4.0: the Files tab as three rows, deleting whole animation folders, the Fonts page with
pictures and Delete, Settings readout and Sign out on Diagnostics. Every part is tried on a
brand-new board and on a board carrying settings saved by 2.3.0."""
import io
import json
import os
import re
import shutil
import socket
import time

import pytest
from PIL import Image

from rpi2dmd_plus import messages, system
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer
from test_v23 import get, post

# What 2.3.0 wrote on a board like Paul's, with a card font in use by the clock and by messages.
SAVED_BY_2_3_0 = {"schema": 4, "clock_style": "own", "clock_font": "Polices/Chunky.ttf", "clock_size": 20, "msg_font": "Polices/Chunky.ttf",
                  "msg_size": "large", "msg_colour": "red", "gif_off": ["Halloween"], "splash_on": True, "splash_secs": 3,
                  "corner_clock_size": "regular", "feat_feed": True, "info_secs": 20.5}
FOLDERS = {"Halloween": 3, "Pinball": 2, "Arcade": 1, "Christmas": 1, "Cars": 1, "Music": 1, "Films": 1, "Sport": 1}


def fill(media):
    for f, n in FOLDERS.items():
        os.makedirs(os.path.join(media, "gif", f), exist_ok=True)
        for i in range(n):
            Image.new("RGB", (8, 8)).save(os.path.join(media, "gif", f, "A%d.gif" % i))
    d = os.path.join(media, "fonts", "Polices")
    os.makedirs(d, exist_ok=True)
    src = os.path.join(os.path.dirname(messages.__file__), "fonts")
    shutil.copy(os.path.join(src, "VT323-Regular.ttf"), os.path.join(d, "Chunky.ttf"))
    shutil.copy(os.path.join(src, "Silkscreen-Regular.ttf"), os.path.join(media, "fonts", "Goudy Stout Extra.ttf"))
    Image.new("RGB", (8, 8)).save(os.path.join(media, "fonts", "PatternSpiral.gif"))


@pytest.fixture(params=[False, True], ids=["new board", "upgraded from 2.3.0"])
def board(request, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "clock_synced", lambda: True)
    d = tmp_path / "b"
    d.mkdir()
    fill(str(d / "media"))
    if request.param:
        (d / "settings.json").write_text(json.dumps(SAVED_BY_2_3_0))
    app = App(str(d), str(d / "media"), simulate=True)
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.15)
    return app, "http://127.0.0.1:%d" % port, request.param


def page(base, path):
    code, body = get(base + path)
    assert code == 200, path
    return body.decode()


def test_the_manager_is_four_rows(board):
    app, base, _up = board
    body = page(base, "/files")
    assert body.count("class=srow") == 4 and "class=one" in body
    assert (body.index("<b>Add animations</b>") < body.index("<b>Add fonts</b>") < body.index("<b>Installed animations</b>")
            < body.index("<b>Installed fonts</b>"))
    assert "8 folders · 11 animations" in body and "6 fonts" in body
    for gone in ("Settings file", "View the settings", "Look again", "Ticked folders play", "Media folder"):
        for p in ("/files", "/files/add", "/files/folders", "/files/fonts"):
            assert gone not in page(base, p), (gone, p)


def test_upload_page(board):
    app, base, _up = board
    body = page(base, "/files/add")
    assert "Drop files here" in body and ">Halloween</option>" in body and body.index(">New folder</option>") < body.index(">Halloween</option>") and "onts" not in body.split("<div class=title>")[1].split("<script>")[0]
    assert "Drop files here" in page(base, "/files/addfonts")
    req = __import__("urllib.request").request.Request(base + "/files/upload?dir=fonts&name=New.ttf", method="PUT",
                                                       data=open(os.path.join(app.media_dir, "fonts", "Polices", "Chunky.ttf"), "rb").read())
    req.add_header("Authorization", "Basic " + __import__("base64").b64encode(b"admin:turbodmd").decode())
    assert __import__("urllib.request").request.urlopen(req).status == 200
    assert "<b>New</b>" in page(base, "/files/fonts?p=1")


def test_folders_on_off_and_refresh(board):
    app, base, up = board
    body = page(base, "/files/folders")
    assert body.count('class="oo ') == 5 and "Page 1 of 2" in body            # eight folders: five, then three
    assert (re.search(r'name=k value="Halloween">.*?class="oo (on|off)', body).group(1) == "off") is up                       # a folder switched off in 2.3.0 stays off
    assert ">Save<" not in body and ">Refresh<" in body
    second = page(base, "/files/folders?p=1")
    assert second.count('class="oo ') == 3 and "<b>Sport</b>" in second and ">Previous</a>" in second
    # a button changes only its own folder
    post(base, "/files/folders", k="Pinball", on="0", p="1")
    assert "Pinball" in app.settings["gif_off"] and ("Halloween" in app.settings["gif_off"]) is up
    post(base, "/files/folders", k="Pinball", on="1")
    assert "Pinball" not in app.settings["gif_off"]
    os.makedirs(os.path.join(app.media_dir, "gif", "Zebra"))
    Image.new("RGB", (8, 8)).save(os.path.join(app.media_dir, "gif", "Zebra", "Z.gif"))
    assert "Zebra" not in app.library.categories
    post(base, "/files/folders", a="refresh")
    assert "Zebra" in app.library.categories


def test_delete_a_whole_folder(board):
    app, base, up = board
    body = page(base, "/files/folders")
    assert 'aria-label="Delete Halloween"' in body and "Delete Halloween and its 3 animations?" in body
    post(base, "/files/folders", a="delete", f="Halloween")
    assert not os.path.exists(os.path.join(app.media_dir, "gif", "Halloween"))
    assert "Halloween" not in app.library.categories and "Halloween" not in app.settings["gif_off"]
    assert os.path.isdir(os.path.join(app.media_dir, "gif", "Pinball")) and app.library.total == 8
    # nothing outside the animation folders can be named
    for bad in ("../fonts", "..", "/etc", "Pinball/../../fonts", "Nothing"):
        post(base, "/files/folders", a="delete", f=bad)
    assert os.path.exists(os.path.join(app.media_dir, "fonts", "PatternSpiral.gif")) and app.library.total == 8
    # animations lying beside the folders are one group too
    Image.new("RGB", (8, 8)).save(os.path.join(app.media_dir, "gif", "Loose.gif"))
    app.library.scan()
    post(base, "/files/folders", a="delete", f="(no folder)")
    assert not os.path.exists(os.path.join(app.media_dir, "gif", "Loose.gif")) and app.library.total == 8


def test_fonts_page_pictures_and_delete(board):
    app, base, up = board
    first, second = page(base, "/files/fonts"), page(base, "/files/fonts?p=1")
    assert [n in first for n in ("<b>Classic</b>", "<b>Arcade</b>", "<b>Silkscreen</b>", "<b>Terminal</b>")] == [True] * 4
    assert first.count("<img src=\"/files/font.png") == 5 and "uilt-in" not in first + second
    assert first.count(">Delete<") == 1 and second.count(">Delete<") == 1          # only the fonts on the card
    seen = set()
    for key, shown in messages.font_choices(app.media_dir):
        code, png = get(base + "/files/font.png?f=" + __import__("urllib.parse").parse.quote(key, safe=""))
        img = Image.open(io.BytesIO(png)).convert("RGB")
        assert code == 200 and img.size == (236, 40) and img.getbbox(), key        # something is drawn
        seen.add(img.tobytes())
    assert len(seen) >= 4                                                           # the pictures differ from font to font
    assert get(base + "/files/font.png?f=../../etc/passwd")[0] == 404
    post(base, "/files/fonts", a="delete", f="Polices/Chunky.ttf")
    assert not os.path.exists(os.path.join(app.media_dir, "fonts", "Polices", "Chunky.ttf"))
    assert "Chunky" not in page(base, "/files/fonts") + page(base, "/message") + page(base, "/display")
    # the clock and messages that used it fall back; other settings stay
    assert app.settings["clock_style"] == "run18" and app.settings["msg_font"] == "arcade"
    if up:
        assert app.settings["msg_size"] == "large" and app.settings["clock_size"] == 20
    # a font that came with the board, a picture, or a file outside the folder cannot be deleted
    for bad in ("builtin:VT323-Regular.ttf", "PatternSpiral.gif", "../gif/Pinball/A0.gif", "../../settings.json", "arcade"):
        post(base, "/files/fonts", a="delete", f=bad)
    assert os.path.exists(os.path.join(app.media_dir, "fonts", "PatternSpiral.gif"))
    assert os.path.exists(os.path.join(os.path.dirname(messages.__file__), "fonts", "VT323-Regular.ttf"))
    assert os.path.exists(os.path.join(app.media_dir, "gif", "Pinball", "A0.gif"))


def test_readout_is_on_diagnostics_and_sign_out_with_the_board_password(board):
    app, base, _up = board
    diag = page(base, "/diag")
    assert "<b>Settings readout</b>" in diag and "/diag/readout" in diag and "action=/logout" in page(base, "/settings/password")      # 2.13.0: Sign out moved
    for p in ("/", "/display", "/feeds", "/files", "/files/add", "/files/folders", "/files/fonts", "/wifi", "/updates", "/info", "/settings"):
        body = page(base, p)
        assert "Sign out" not in body and "config.txt" not in body, p
    code, txt = get(base + "/config.txt")
    assert code == 200 and json.loads(txt)["msg_font"] and "rpi2dmd" not in txt.decode()
