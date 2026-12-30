"""The board's own sign-in page: cookie passes, Show buttons, lock-out, sign out."""
import base64
import http.client
import json
import os
import socket
import time
import urllib.parse

import pytest

from rpi2dmd_plus import sessions as sessmod
from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer


@pytest.fixture()
def board(tmp_path):
    app = App(str(tmp_path), str(tmp_path / "media"), simulate=True)
    app.settings.update({"admin_password": "open sesame"})
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.2)
    return app, port


def call(port, method, path, form=None, cookie=None, html=True, basic=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {}
    if html:
        h["Accept"] = "text/html,application/xhtml+xml"
    if cookie:
        h["Cookie"] = "other=1; %s=%s" % (sessmod.COOKIE, cookie)
    if basic:
        h["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form)
        h["Content-Type"] = "application/x-www-form-urlencoded"
    c.request(method, path, body, h)
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
    c.close()
    return out


def sign_in(port, keep=True, password="open sesame"):
    form = {"username": "admin", "password": password}
    if keep:
        form["keep"] = "1"
    code, hdrs, body = call(port, "POST", "/login", form)
    ck = hdrs.get("Set-Cookie", "")
    tok = ck.split(";")[0].split("=", 1)[1] if ck else ""
    return code, hdrs, body, tok


def test_not_signed_in(board):
    app, port = board
    code, hdrs, _ = call(port, "GET", "/")
    assert code == 303 and hdrs["Location"] == "/login"
    # a program (no "I want a web page") gets a plain 401 and never the browser's pop-up box
    code, hdrs, _ = call(port, "GET", "/api/state", html=False)
    assert code == 401 and "WWW-Authenticate" not in hdrs
    code, hdrs, _ = call(port, "POST", "/action", {"a": "clock"})
    assert code == 401 and "WWW-Authenticate" not in hdrs


def test_sign_in_page(board):
    app, port = board
    code, _, body = call(port, "GET", "/login")
    assert code == 200
    assert "autocomplete=current-password" in body and "autocomplete=username" in body     # so a phone offers to save it
    assert ">Show</button>" in body and "Keep me signed in on this device" in body
    assert "<nav>" not in body and "Sign out" not in body
    assert "open sesame" not in body


def test_wrong_password_says_so(board):
    app, port = board
    code, hdrs, body, tok = sign_in(port, password="open sesame ")
    assert code == 200 and "Wrong board password" in body and "Set-Cookie" not in hdrs and tok == ""
    assert "open sesame" not in body


def test_keep_me_signed_in(board):
    app, port = board
    code, hdrs, _, tok = sign_in(port)
    ck = hdrs["Set-Cookie"]
    assert code == 303 and hdrs["Location"] == "/" and len(tok) == 32
    assert "HttpOnly" in ck and "SameSite=Lax" in ck and "Path=/" in ck and "Max-Age=31536000" in ck
    code, _, body = call(port, "GET", "/wifi", cookie=tok)
    assert code == 200 and "Sign out" not in body and "<nav>" in body
    code, _, body = call(port, "GET", "/diag", cookie=tok)        # 2.13.0: Sign out is with the board password
    assert code == 200 and "Sign out" not in body and ">Export all settings<" in body
    code, _, body = call(port, "GET", "/settings/password", cookie=tok)
    assert code == 200 and ">Sign out</button>" in body and "action=/logout" in body
    assert call(port, "GET", "/", cookie="0" * 32)[0] == 303
    assert call(port, "GET", "/", cookie="")[0] == 303
    # only a fingerprint of the pass is on the card, in a file only root can read
    p = os.path.join(app.state_dir, "sessions.json")
    raw = open(p).read()
    assert tok not in raw and len(json.loads(raw)["sessions"]) == 1
    assert os.stat(p).st_mode & 0o077 == 0
    # still signed in after a restart
    again = sessmod.Sessions(p)
    assert again.ok(tok)
    # already signed in: the sign-in page sends you Home
    assert call(port, "GET", "/login", cookie=tok)[0] == 303


def test_without_keep_lasts_until_the_browser_closes(board):
    app, port = board
    _, hdrs, _, tok = sign_in(port, keep=False)
    assert "Max-Age" not in hdrs["Set-Cookie"]
    assert call(port, "GET", "/", cookie=tok)[0] == 200


def test_sign_out_forgets_this_device_only(board):
    app, port = board
    a = sign_in(port)[3]
    b = sign_in(port)[3]
    code, hdrs, _ = call(port, "POST", "/logout", {}, cookie=b)
    assert code == 303 and hdrs["Location"] == "/login" and "Max-Age=0" in hdrs["Set-Cookie"]
    assert call(port, "GET", "/", cookie=b)[0] == 303
    assert call(port, "GET", "/", cookie=a)[0] == 200


def test_five_devices(board):
    app, port = board
    toks = [sign_in(port)[3] for _ in range(6)]
    assert call(port, "GET", "/", cookie=toks[0])[0] == 303          # the oldest dropped off
    assert all(call(port, "GET", "/", cookie=t)[0] == 200 for t in toks[1:])
    assert app.sessions.count() == sessmod.MAX_DEVICES


def test_lock_out_after_five_wrong_tries(board):
    app, port = board
    for _ in range(5):
        sign_in(port, password="guess")
    code, _, body, tok = sign_in(port)
    assert code == 200 and "Too many wrong tries" in body and tok == ""
    app.sessions._locked_until = 0          # a minute later
    assert sign_in(port)[0] == 303


def test_changing_the_password_signs_everyone_out(board):
    app, port = board
    a = sign_in(port)[3]
    b = sign_in(port)[3]
    code, _, body = call(port, "POST", "/settings/password", {"p1": "secret1 ", "p2": "secret1 "}, cookie=a)
    assert code == 200 and "NOT changed" in body and app.settings["admin_password"] == "open sesame"
    code, hdrs, _ = call(port, "POST", "/settings/password", {"p1": "new-pass-1", "p2": "new-pass-1"}, cookie=a)
    assert code == 303 and hdrs["Location"] == "/login?changed=1" and app.settings["admin_password"] == "new-pass-1"
    assert call(port, "GET", "/", cookie=a)[0] == 303 and call(port, "GET", "/", cookie=b)[0] == 303
    code, _, body = call(port, "GET", "/login?changed=1")
    assert code == 200 and "Board password changed. Sign in with the new board password." in body
    assert sign_in(port)[0] == 200 and sign_in(port, password="new-pass-1")[0] == 303


def test_programs_can_still_send_the_password(board):
    app, port = board
    assert call(port, "GET", "/api/state", html=False, basic="admin:open sesame")[0] == 200
    assert call(port, "GET", "/api/state", html=False, basic="admin:wrong")[0] == 401


def test_show_buttons_on_every_password_box(board):
    app, port = board
    tok = sign_in(port)[3]
    for path in ("/settings/password", "/feeds", "/display", "/login?changed=1"):
        body = call(port, "GET", path, cookie=tok)[2]
        assert body.count("type=password") == body.count(">Show</button>"), path
    body = call(port, "GET", "/settings/password", cookie=tok)[2]
    assert body.count("type=password") == 2 and "autocomplete=new-password" in body
    assert ">Restart</button>" in call(port, "GET", "/settings/system", cookie=tok)[2]


def test_setup_page_password(board):
    app, port = board
    app.wifi.ap = True
    try:
        h = {"Host": "192.168.4.1"}
        code, _, body = call(port, "GET", "/setup")
        assert code == 200 and "<nav>" not in body and "Sign out" not in body and ">Show</button>" in body
        tok = sign_in(port)[3]
        code, _, body = call(port, "POST", "/setup", {"ssid": "HomeNet", "password": "x", "admin": "abc"})
        assert "NOT changed" in body and app.settings["admin_password"] == "open sesame"
        code, _, body = call(port, "POST", "/setup", {"ssid": "", "admin": "better-pass"})
        assert "Pick a network first" in body and app.settings["admin_password"] == "open sesame"
    finally:
        app.wifi.ap = False
