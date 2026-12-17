"""Vestaboard-compatible Local API on port 7000, answering exactly as the Runboard and
vesta_emu.py do, so Mintyserver treats this board as just another Vestaboard Note.

  POST /local-api/message     [[15 codes] x3] or {"characters": [...], "strategy": ...,
                              "step_interval_ms": 60, "step_size": 1}
                              -> 201 {"message":"ok"} | 400 bad json/shape/code | 401 wrong key
  GET  /local-api/message     -> 200 the last 3 x 15 array
  POST /local-api/enablement  -> 200 {"message":"Local API enabled"}  (the key is never given out)
  POST /emu/mode              {"mode":"note"|"dmd"|"toggle"} -> 200 {"note_mode": true|false}
  Extras: POST /local-api/animation {"name": ...} or {"index": n}; POST /local-api/text (plain, '|' = new line)
Key: header X-Vestaboard-Local-Api-Key. An empty key setting accepts any key (testing only).
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import note


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        server_version = "TurboDMD-Colour"
        protocol_version = "HTTP/1.1"

        def _send(self, code, obj):
            body = json.dumps(obj, separators=(",", ":")).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authed(self):
            key = app.settings["api_key"]
            if not key or self.headers.get("X-Vestaboard-Local-Api-Key") == key:
                return True
            self._send(401, {"error": "unauthorized"})
            return False

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n > 0 else b""

        def do_GET(self):
            if self.path.split("?")[0] != "/local-api/message":
                return self._send(404, {"error": "not found"})
            if self._authed():
                self._send(200, app.engine.board)

        def do_POST(self):
            path = self.path.split("?")[0]
            raw = self._body()
            if path == "/local-api/text":
                if not self._authed():
                    return
                text = raw.decode("utf-8", "replace")
                board = note.text_to_board(text)
                app.engine.show_message(board)
                app.log_message("API text")
                return self._send(201, board)
            try:
                data = json.loads(raw) if raw.strip() else None
            except ValueError:
                return self._send(400, {"error": "bad json"})
            if path == "/emu/mode":      # no key needed, as in vesta_emu.py
                mode = data.get("mode") if isinstance(data, dict) else None
                {"note": app.engine.enter_note, "dmd": app.engine.exit_note,
                 "toggle": app.engine.toggle_note}.get(mode, lambda: None)()
                return self._send(200, {"note_mode": app.engine.note_mode})
            if path == "/local-api/enablement":
                # A real Vestaboard hands out its key here. This board never does: the key is
                # chosen on the Display page and typed into Mintyserver by hand.
                return self._send(200, {"message": "Local API enabled"})
            if path == "/local-api/animation":
                if not self._authed():
                    return
                d = data if isinstance(data, dict) else {}
                f = None
                if isinstance(d.get("name"), str):
                    f = app.library.find(d["name"])
                elif isinstance(d.get("index"), int):
                    f = app.library.find(str(d["index"]))
                if not f or not app.engine.play(f):
                    return self._send(404, {"error": "animation not found"})
                return self._send(201, {"ok": True, "name": f.rsplit("/", 1)[-1][:-4]})
            if path != "/local-api/message":
                return self._send(404, {"error": "not found"})
            if not self._authed():
                return
            strategy, step, size = None, 0, 1
            chars = data
            if isinstance(data, dict):
                chars = data.get("characters")
                strategy = data.get("strategy") if isinstance(data.get("strategy"), str) else None
                try:
                    step = int(data.get("step_interval_ms") or 0)
                    size = int(data.get("step_size") or 1)
                except (TypeError, ValueError):
                    return self._send(400, {"error": "bad step values"})
                if strategy is not None and strategy not in note.STRATEGIES:
                    return self._send(400, {"error": "unknown strategy", "strategies": sorted(note.STRATEGIES)})
            if not note.valid(chars):
                return self._send(400, {"error": "expected 3x15 array of codes 0-71"})
            app.engine.show_message(chars, strategy, step, size)
            app.log_message("Mintyserver")
            self._send(201, {"message": "ok"})

        def log_message(self, *a):
            pass

    return H


class LocalApi:
    def __init__(self, app, port=7000, host=""):
        self.httpd = ThreadingHTTPServer((host, port), make_handler(app))
        self.httpd.daemon_threads = True

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, name="local-api", daemon=True).start()

    def stop(self):
        self.httpd.shutdown()
