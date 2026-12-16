"""The web pages (port 80): a small threaded HTTP server with password protection."""
import base64
import hmac
import json
import os
import re
import shutil
import threading
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import wifi as wifimod
from . import pages

STATIC = os.path.join(os.path.dirname(__file__), "static")
MAX_FORM = 2 * 1024 * 1024
MAX_UPLOAD = 1024 * 1024 * 1024


class Request:
    def __init__(self, h, method):
        self.h = h
        self.method = method
        u = urllib.parse.urlsplit(h.path)
        self.path = u.path
        self.query = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
        self.form = {}
        self.formlists = {}
        self.json = None

    def arg(self, k, default=""):
        return self.form.get(k, self.query.get(k, default))

    def has(self, k):
        return k in self.form or k in self.query


def make_handler(app):
    routes = pages.routes(app)

    class H(BaseHTTPRequestHandler):
        server_version = "TurboDMD-Colour"
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        # ---- responses ----
        def send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def redirect(self, where):
            self.send(303, "", headers={"Location": where})

        # ---- password ----
        def authed(self):
            s = app.settings
            h = self.headers.get("Authorization", "")
            if h.startswith("Basic "):
                try:
                    user, _, pw = base64.b64decode(h[6:]).decode("utf-8", "replace").partition(":")
                    if hmac.compare_digest(user, s["admin_user"]) and hmac.compare_digest(pw, str(s["admin_password"])):
                        return True
                except ValueError:
                    pass
            return False

        def ask_password(self):
            self.send(401, pages.page("Password needed", "<p>Please sign in as <b>%s</b>.</p>" % pages.esc(app.settings["admin_user"])),
                      headers={"WWW-Authenticate": 'Basic realm="TurboDMD Colour", charset="UTF-8"'})

        # ---- methods ----
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            self.handle_req("GET")

        def do_POST(self):
            self.handle_req("POST")

        def do_PUT(self):
            self.handle_req("PUT")

        def handle_req(self, method):
            try:
                req = Request(self, method)
                # captive portal: while the setup hotspot is open, everything leads to /setup
                if app.wifi.ap and not req.path.startswith(("/setup", "/static/", "/preview.png")):
                    host = (self.headers.get("Host") or "").split(":")[0]
                    if host not in (wifimod.AP_ADDR,) or req.path in ("/generate_204", "/hotspot-detect.html", "/ncsi.txt", "/connecttest.txt"):
                        return self.redirect("http://%s/setup" % wifimod.AP_ADDR)
                if req.path.startswith("/static/"):
                    return self.static(req.path[8:])
                if req.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico"):
                    return self.icon()
                route = routes.get(req.path)
                if not route:
                    return self.send(404, pages.page("Not found", "<p>No page here. <a href=/>Home</a></p>"))
                fn, public = route
                guest = public == "guest" and app.settings["guest_scoreboard"]
                setup_open = public == "setup" and app.wifi.ap
                if not (public is True or guest or setup_open or self.authed()):
                    return self.ask_password()
                if method == "PUT":
                    return self.upload(req)
                if method == "POST":
                    self.read_form(req)
                out = fn(req)
                if out is None:
                    return
                if isinstance(out, tuple) and out[0] == "redirect":
                    return self.redirect(out[1])
                if isinstance(out, tuple) and out[0] == "raw":
                    _, code, body, ctype, hdrs = out
                    return self.send(code, body, ctype, hdrs)
                if isinstance(out, (dict, list)):
                    return self.send(200, json.dumps(out), "application/json")
                return self.send(200, out)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                app.log.add("Web page error on %s: %s" % (self.path, e))
                try:
                    self.send(500, pages.page("Something went wrong", "<p>%s</p><p><a href=/>Home</a></p>" % pages.esc(str(e))))
                except Exception:
                    pass

        def read_form(self, req):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_FORM:
                raise ValueError("form too big")
            raw = self.rfile.read(n) if n else b""
            ctype = self.headers.get("Content-Type", "")
            if "application/json" in ctype:
                try:
                    req.json = json.loads(raw or b"null")
                except ValueError:
                    req.json = None
                return
            if "x-www-form-urlencoded" in ctype or not ctype:
                pairs = urllib.parse.parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True)
                for k, v in pairs:
                    req.form[k] = v
                    req.formlists.setdefault(k, []).append(v)

        def upload(self, req):
            """PUT /files/upload?dir=gif/Arcade&name=x.gif  (the Files page sends one file at a time).
            A .zip is unpacked into the folder."""
            folder = req.query.get("dir", "")
            name = os.path.basename(req.query.get("name", ""))
            root = os.path.realpath(app.media_dir)
            dest_dir = os.path.realpath(os.path.join(root, folder))
            if not (dest_dir == root or dest_dir.startswith(root + os.sep)) or not name or name.startswith("."):
                return self.send(400, json.dumps({"error": "bad folder or name"}), "application/json")
            if not re.search(r"\.(gif|png|jpe?g|bmp|webp|ttf|otf|zip|txt)$", name, re.I):
                return self.send(400, json.dumps({"error": "only pictures, fonts, .txt and .zip files"}), "application/json")
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_UPLOAD:
                return self.send(400, json.dumps({"error": "file too big or empty"}), "application/json")
            os.makedirs(dest_dir, exist_ok=True)
            tmp = os.path.join(dest_dir, ".upload-" + name)
            left = n
            with open(tmp, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 16, left))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
            if left:
                os.remove(tmp)
                return self.send(400, json.dumps({"error": "upload cut short"}), "application/json")
            if name.lower().endswith(".zip"):
                count = 0
                try:
                    with zipfile.ZipFile(tmp) as z:
                        for m in z.infolist():
                            if m.is_dir() or not re.search(r"\.(gif|png|jpe?g|bmp|webp|ttf|otf)$", m.filename, re.I):
                                continue
                            target = os.path.realpath(os.path.join(dest_dir, m.filename))
                            if not target.startswith(dest_dir + os.sep):
                                continue
                            os.makedirs(os.path.dirname(target), exist_ok=True)
                            with z.open(m) as src, open(target, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                            count += 1
                finally:
                    os.remove(tmp)
                app.library.scan()
                app.log.add("Unpacked %d files from %s into %s" % (count, name, folder or "/"))
                return self.send(200, json.dumps({"ok": True, "files": count}), "application/json")
            os.replace(tmp, os.path.join(dest_dir, name))
            app.library.scan()
            return self.send(200, json.dumps({"ok": True}), "application/json")

        def static(self, name):
            p = os.path.realpath(os.path.join(STATIC, name))
            if not p.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(p):
                return self.send(404, "not found", "text/plain")
            ctype = {"css": "text/css", "js": "application/javascript", "png": "image/png",
                     "svg": "image/svg+xml"}.get(p.rsplit(".", 1)[-1], "application/octet-stream")
            with open(p, "rb") as f:
                self.send(200, f.read(), ctype, {"Cache-Control": "max-age=3600"})

        def icon(self):
            # your own home-screen icon, if you put one in the media folder; else the built-in one
            for p in (os.path.join(app.media_dir, "apple-touch-icon.png"), os.path.join(STATIC, "icon.png")):
                if os.path.isfile(p):
                    with open(p, "rb") as f:
                        return self.send(200, f.read(), "image/png", {"Cache-Control": "max-age=86400"})
            return self.send(404, "", "text/plain")

    return H


class WebServer:
    def __init__(self, app, port=80):
        self.httpd = ThreadingHTTPServer(("", port), make_handler(app))
        self.httpd.daemon_threads = True

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, name="web", daemon=True).start()
