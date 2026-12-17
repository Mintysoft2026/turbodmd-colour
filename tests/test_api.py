"""The Local API must answer exactly like the Runboard / vesta_emu.py."""
import json
import socket
import time
import urllib.error
import urllib.request

import pytest

from rpi2dmd_plus.app import App
from rpi2dmd_plus.localapi import LocalApi


def free_port():
    s = socket.socket(); s.bind(("", 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    d = tmp_path_factory.mktemp("state")
    app = App(str(d), str(d / "media"), simulate=True)
    app.settings.update({"api_key": "k1"})
    port = free_port()
    LocalApi(app, port).start()
    time.sleep(0.2)
    return app, "http://127.0.0.1:%d" % port


def call(url, method="GET", body=None, key="k1"):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    if key:
        req.add_header("X-Vestaboard-Local-Api-Key", key)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_post_and_get(api):
    app, base = api
    board = [[8, 9] + [0] * 13, [0] * 15, [63] + [0] * 14]
    assert call(base + "/local-api/message", "POST", board) == (201, {"message": "ok"})
    assert call(base + "/local-api/message") == (200, board)
    assert app.engine.note_mode


def test_strategy_form(api):
    _, base = api
    body = {"characters": [[1] * 15, [2] * 15, [3] * 15], "strategy": "column", "step_interval_ms": 60, "step_size": 1}
    assert call(base + "/local-api/message", "POST", body)[0] == 201


def test_errors(api):
    _, base = api
    assert call(base + "/local-api/message", "POST", b"{bad")[0] == 400
    assert call(base + "/local-api/message", "POST", [[0] * 15] * 2)[0] == 400
    assert call(base + "/local-api/message", "POST", [[99] * 15] * 3)[0] == 400
    assert call(base + "/local-api/message", "POST", [[0] * 15] * 3, key="wrong") == (401, {"error": "unauthorized"})
    assert call(base + "/local-api/message", key="wrong")[0] == 401
    assert call(base + "/nope")[0] == 404


def test_enablement_and_mode(api):
    app, base = api
    code, d = call(base + "/local-api/enablement", "POST", b"")
    assert code == 200 and d == {"message": "Local API enabled"}      # 2.0.0: the key is never given out
    assert call(base + "/emu/mode", "POST", {"mode": "dmd"}, key=None) == (200, {"note_mode": False})
    assert call(base + "/emu/mode", "POST", {"mode": "note"}, key=None) == (200, {"note_mode": True})
    assert call(base + "/emu/mode", "POST", {"mode": "toggle"}, key=None) == (200, {"note_mode": False})


def test_text_extra(api):
    _, base = api
    code, b = call(base + "/local-api/text", "POST", b"HI|THERE")
    assert code == 201 and b[0][6] == 8 and b[0][7] == 9
