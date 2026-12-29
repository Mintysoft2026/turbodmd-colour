"""The web pages (port 80): a small threaded HTTP server with password protection.

People sign in on the board's own sign-in page and the browser keeps a pass (see sessions.py).
Programs can still send the user name and password with each request (HTTP Basic)."""
import base64
import errno
import functools
import gzip
import hmac
import json
import os
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import fonts, uploads
from .. import sessions as sessmod
from .. import wifi as wifimod
from . import pages

STATIC = os.path.join(os.path.dirname(__file__), "static")
BRANDING = os.path.join(os.path.dirname(os.path.dirname(__file__)), "branding")   # the logos: not under the GPL, see BRANDING.md
MAX_FORM = 2 * 1024 * 1024
MAX_UPLOAD = 1024 * 1024 * 1024


@functools.lru_cache(maxsize=32)
def static_file(path):
    """A file of this version (they never change while the app runs) and, for text, its compressed copy."""
    with open(path, "rb") as f:
        body = f.read()
    return body, gzip.compress(body, 9, mtime=0) if path.endswith((".css", ".js")) else None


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
        disable_nagle_algorithm = True        # an answer goes out at once, not after the phone has confirmed its first part

        def log_message(self, *a):
            pass

        # ---- responses ----
        def send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            if code != 204:                       # 204 is "nothing to send"
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
            for k, v in {"Cache-Control": "no-store", **(headers or {})}.items():      # one Cache-Control, never two
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD" and body:
                self.wfile.write(body)

        def redirect(self, where):
            self.send(303, "", headers={"Location": where})

        # ---- password ----
        def token(self):
            return sessmod.token_from(self.headers.get("Cookie", ""))

        def authed(self):
            s = app.settings
            if app.sessions.ok(self.token()):
                return True
            h = self.headers.get("Authorization", "")
            if h.startswith("Basic "):
                try:
                    user, _, pw = base64.b64decode(h[6:]).decode("utf-8", "replace").partition(":")
                    if hmac.compare_digest(user, s["admin_user"]) and hmac.compare_digest(pw, str(s["admin_password"])):
                        return True
                except ValueError:
                    pass
            return False

        def ask_password(self, method):
            # A person opening a page goes to the sign-in page. Anything else (a program, a form
            # sent after the pass ran out) gets a plain "not signed in" answer. No
            # WWW-Authenticate header, so the browser's own password box never pops up.
            if method == "GET" and "text/html" in self.headers.get("Accept", ""):
                return self.redirect("/login")
            self.send(401, pages.page("Sign in first", "<p>You are not signed in. <a href=/login>Sign in</a></p>", bare=True))

        def login(self, req):
            """GET /login shows the sign-in page; POST checks the password and hands out the pass."""
            s = app.settings
            if req.method != "POST":
                if self.authed() and not req.has("changed"):
                    return self.redirect("/")
                note = "Board password changed. Sign in with the new board password." if req.has("changed") else ""
                return self.send(200, pages.login_page(s["admin_user"], note, False))
            self.read_form(req)
            if app.sessions.locked():
                return self.send(200, pages.login_page(s["admin_user"], "Too many wrong tries. Wait a minute, then try again."))
            if not hmac.compare_digest(req.arg("password").encode(), str(s["admin_password"]).encode()):
                app.sessions.wrong()
                app.log.add("Wrong board password on the sign-in page")
                return self.send(200, pages.login_page(s["admin_user"], "Wrong board password. Capital letters matter."))
            app.sessions.right()
            tok = app.sessions.new()
            app.log.add("Signed in on the web pages")
            self.send(303, "", headers={"Location": "/", "Set-Cookie": sessmod.cookie(tok, req.has("keep"))})

        def logout(self):
            app.sessions.forget(self.token())
            self.send(303, "", headers={"Location": "/login", "Set-Cookie": sessmod.clear_cookie()})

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
                if method in ("POST", "PUT"):
                    self.close_connection = True      # an answer sent before the form was read must not leave it on the line
                # captive portal: while the setup hotspot is open, everything leads to /setup
                if app.wifi.ap and not req.path.startswith(("/setup", "/static/", "/preview.png", "/login", "/logout", "/manifest.webmanifest")):
                    host = (self.headers.get("Host") or "").split(":")[0]
                    if host not in (wifimod.AP_ADDR,) or req.path in ("/generate_204", "/hotspot-detect.html", "/ncsi.txt", "/connecttest.txt"):
                        return self.redirect("http://%s/setup" % wifimod.AP_ADDR)
                if req.path.startswith("/static/"):
                    return self.static(req.path[8:], req.has("v"))
                if req.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico"):
                    return self.icon()
                if req.path == "/manifest.webmanifest":      # lets Android add the board to the home screen with its icon
                    return self.send(200, json.dumps(pages.MANIFEST), "application/manifest+json", {"Cache-Control": "max-age=3600"})
                if req.path == "/login" and method in ("GET", "POST"):
                    return self.login(req)
                if req.path == "/logout" and method == "POST":
                    return self.logout()
                route = routes.get(req.path)
                if not route:
                    return self.send(404, pages.page("Not found", "<p>No page here. <a href=/>Home</a></p>", bare=True))
                fn, public = route
                guest = public == "guest" and app.settings["guest_scoreboard"]
                setup_open = public == "setup" and app.wifi.ap
                if not (public is True or guest or setup_open or self.authed()):
                    return self.ask_password(method)
                if method != "GET":
                    app.webuse.used()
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
                if "auto=1" not in self.headers.get("Cookie", ""):      # Home loads itself again when its buttons change
                    app.webuse.used()             # a whole page: somebody opened it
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
            """PUT /files/upload?dir=gif/Arcade&name=x.gif  (the Add pages send one file at a time).
            The file is checked before it is kept, and a .zip is unpacked: see uploads.py."""
            answer = lambda code, **d: self.send(code, json.dumps(d), "application/json")
            folder, name = req.query.get("dir", ""), os.path.basename(req.query.get("name", ""))
            root = os.path.realpath(app.media_dir)
            dest_dir = os.path.realpath(os.path.join(root, folder))
            kind = uploads.folder_name(folder)
            if not kind or not dest_dir.startswith(root + os.sep) or not name or name.startswith("."):
                return answer(400, error="bad folder or name")
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_UPLOAD:
                return answer(400, error="the file is empty." if n <= 0 else "it is too big.")
            os.makedirs(os.path.join(root, folder.split("/")[0]), exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".upload-", dir=root)
            try:
                left = n
                with os.fdopen(fd, "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 16, left))
                        if not chunk:
                            break
                        f.write(chunk)
                        left -= len(chunk)
                if left:
                    return answer(400, error="the upload was cut short.")
                os.chmod(tmp, 0o644)
                added, refused = uploads.add(tmp, name, dest_dir, kind)
            except OSError as e:
                app.log.add("Upload of %s failed: %s" % (name, e))
                return answer(500, error="the card is full." if e.errno == errno.ENOSPC else "it could not be saved on the card.")
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
            if added:
                app.library.scan()
                fonts._load.cache_clear()
                app.log.add("Added %d file%s from %s to %s" % (added, "" if added == 1 else "s", name, folder))
                app.changed()
            return answer(200, added=added, refused=[{"name": a, "why": b} for a, b in refused[:uploads.MAX_REASONS]], more=max(0, len(refused) - uploads.MAX_REASONS))

        def static(self, name, keep=False):
            """keep: the address carries the version (?v=), so the phone need never ask for the file again."""
            for folder in (STATIC, BRANDING):
                p = os.path.realpath(os.path.join(folder, name))
                if p.startswith(os.path.realpath(folder) + os.sep) and os.path.isfile(p):
                    break
            else:
                return self.send(404, "not found", "text/plain")
            ctype = {"css": "text/css", "js": "application/javascript", "png": "image/png", "webp": "image/webp",
                     "svg": "image/svg+xml"}.get(p.rsplit(".", 1)[-1], "application/octet-stream")
            headers = {"Cache-Control": "max-age=31536000, immutable" if keep else "max-age=3600"}
            body, small = static_file(p)
            if small:
                headers["Vary"] = "Accept-Encoding"
                if "gzip" in self.headers.get("Accept-Encoding", ""):
                    body, headers["Content-Encoding"] = small, "gzip"
            self.send(200, body, ctype, headers)

        def icon(self):
            # your own home-screen icon, if you put one in the media folder; else the built-in one
            for p in (os.path.join(app.media_dir, "apple-touch-icon.png"), os.path.join(BRANDING, "icon.png")):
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
