import base64
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer

PAGES = ["/", "/display", "/features", "/files", "/wifi", "/updates", "/diag", "/info",
         "/config.txt", "/api/state", "/diag.txt", "/preview.png"]


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    d = tmp_path_factory.mktemp("state")
    app = App(str(d), str(d / "media"), simulate=True)
    app.settings.update({"api_key": "SECRET-API-KEY-1", "trains_key": "SECRET-TRAINS"})
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.2)
    return app, "http://127.0.0.1:%d" % port


def get(url, auth=True, data=None, method=None):
    req = urllib.request.Request(url, data=data, method=method)
    if auth:
        req.add_header("Authorization", "Basic " + base64.b64encode(b"admin:rpi2dmd").decode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_pages_need_password(web):
    _, base = web
    for p in PAGES:
        assert get(base + p, auth=False)[0] == 401, p


def test_pages_load_without_secrets(web):
    _, base = web
    for p in PAGES:
        code, body = get(base + p)
        assert code == 200, p
        assert b"SECRET-API-KEY-1" not in body and b"SECRET-TRAINS" not in body, p


def test_scoreboard_removed(web):
    app, base = web
    assert get(base + "/score")[0] == 404
    code, body = get(base + "/")
    assert b"Scoreboard" not in body and b"Show logo" in body
    assert not app.settings["feat_scoreboard"]


def test_files_folder_switches(web):
    import os
    from PIL import Image
    app, base = web
    for f in ("Halloween", "Pinball"):
        os.makedirs(os.path.join(app.media_dir, "gif", f), exist_ok=True)
        Image.new("RGB", (8, 8)).save(os.path.join(app.media_dir, "gif", f, "A.gif"))
    app.library.scan()
    code, _ = get(base + "/files", data=b"a=folders&on=Pinball", method="POST")
    assert code in (200, 302, 303)
    assert app.settings["gif_off"] == ["Halloween"]
    code, body = get(base + "/files")
    assert b'value="Pinball" checked' in body and b'value="Halloween">' in body


def test_send_message(web):
    app, base = web
    data = urllib.parse.urlencode({"a": "message", "text": "HELLO|THERE"}).encode()
    get(base + "/action", data=data)
    assert app.engine.note_mode and app.engine.board[0][5] == 8


def test_save_display_keeps_secret(web):
    app, base = web
    data = urllib.parse.urlencode({"brightness": "55", "api_key": "", "hold_min": "5"}).encode()
    get(base + "/display", data=data)
    assert app.settings["brightness"] == 55 and app.settings["hold_min"] == 5
    assert app.settings["api_key"] == "SECRET-API-KEY-1"


def test_upload(web):
    app, base = web
    from PIL import Image
    import io
    b = io.BytesIO(); Image.new("RGB", (128, 32), (255, 0, 0)).save(b, "GIF")
    code, _ = get(base + "/files/upload?dir=gif/Test&name=RED.gif", data=b.getvalue(), method="PUT")
    assert code == 200 and app.library.find("RED")
    code, _ = get(base + "/files/upload?dir=../../etc&name=x.gif", data=b"x", method="PUT")
    assert code == 400


def test_features_page_has_the_data_feed(web):
    app, base = web
    code, body = get(base + "/features")
    assert b"Data feed" in body and b"name=feed_prefix" in body.replace(b"'", b"").replace(b'"', b"")
    assert b"mintyserver/feed/turbodmd_colour" in body
    form = urllib.parse.urlencode({"feat_feed": "1", "feed_prefix": " home/pieces/ ", "mqtt_port": "1883"}).encode()
    assert get(base + "/features", data=form)[0] in (200, 303)
    assert app.settings["feat_feed"] and app.settings["feed_prefix"] == "home/pieces"
    form = urllib.parse.urlencode({"feed_prefix": "bad/#", "mqtt_port": "1883"}).encode()
    get(base + "/features", data=form)
    assert not app.settings["feat_feed"] and app.settings["feed_prefix"] == "mintyserver/feed/turbodmd_colour"
    code, body = get(base + "/diag.txt")
    assert b"Data feed: off" in body


def test_home_screen_icons_and_manifest(web):
    import json
    from PIL import Image
    import io
    _, base = web
    code, body = get(base + "/manifest.webmanifest", auth=False)       # Android fetches it without signing in
    m = json.loads(body)
    assert code == 200 and m["name"] == "TurboDMD Colour" and m["display"] == "standalone"
    for icon in m["icons"]:
        code, png = get(base + icon["src"], auth=False)
        assert code == 200 and "%dx%d" % Image.open(io.BytesIO(png)).size == icon["sizes"]
    code, png = get(base + "/apple-touch-icon.png", auth=False)
    assert code == 200 and Image.open(io.BytesIO(png)).size == (180, 180)
    assert b"rel=manifest" in get(base + "/")[1] and b"rel=manifest" in get(base + "/login", auth=False)[1]


def test_install_progress(web):
    import json
    app, base = web
    assert get(base + "/api/update", auth=False)[0] == 401
    d = json.loads(get(base + "/api/update")[1])
    assert d == {"version": "2.1.0", "busy": False, "pct": None, "step": "", "error": ""}
    u = app.updater
    u.busy = True
    try:
        u._progress(42)
        d = json.loads(get(base + "/api/update")[1])
        assert d["busy"] and d["pct"] == 42 and d["step"] == "UPDATING..."
        u._progress(100, "INSTALLING")
        assert json.loads(get(base + "/api/update")[1])["step"] == "INSTALLING"
    finally:
        u.busy = False
        app.engine.set_progress(None)
    from rpi2dmd_plus.web import pages
    html = pages.install_page("2.1.1")
    assert "<progress" in html and "/api/update" in html and "2.1.1" in html and 'from="2.1.0"' in html
