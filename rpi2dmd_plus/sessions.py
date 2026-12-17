"""Who is signed in to the web pages.

The board has its own sign-in page instead of the browser's pop-up box. Signing in gives the
browser a pass (a cookie holding a random token). With "Keep me signed in on this device" the
pass lasts a year; without it, until the browser is closed. Up to MAX_DEVICES devices are
remembered and the oldest drops off when another signs in. Changing the admin password forgets
them all.

Only a SHA-256 of each token is kept on the card (sessions.json in the state folder, readable
by root only), so the file cannot be used to sign in.
"""
import hashlib
import json
import os
import secrets
import threading
import time

COOKIE = "tdc"
MAX_DEVICES = 5
MAX_FAILS = 5
LOCK_SECONDS = 60
KEEP_SECONDS = 365 * 24 * 3600


def _hash(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


class Sessions:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._hashes = []          # oldest first
        self._fails = 0
        self._locked_until = 0.0
        try:
            with open(path) as f:
                d = json.load(f)
            self._hashes = [h for h in d.get("sessions", []) if isinstance(h, str) and len(h) == 64][-MAX_DEVICES:]
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"sessions": self._hashes}, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError:
            pass                    # still works until the next restart

    def new(self):
        """A new pass for a device that has just signed in. Returns the token for its cookie."""
        token = secrets.token_hex(16)
        with self._lock:
            self._hashes.append(_hash(token))
            self._hashes = self._hashes[-MAX_DEVICES:]
            self._save()
        return token

    def ok(self, token):
        if not token or len(token) != 32:
            return False
        h = _hash(token)
        with self._lock:
            return any(secrets.compare_digest(h, x) for x in self._hashes)

    def forget(self, token):
        """Sign one device out."""
        h = _hash(token or "")
        with self._lock:
            if h in self._hashes:
                self._hashes.remove(h)
                self._save()

    def forget_all(self):
        with self._lock:
            self._hashes = []
            self._save()

    def count(self):
        with self._lock:
            return len(self._hashes)

    # ---- wrong passwords ----
    def locked(self, now=None):
        return (now if now is not None else time.monotonic()) < self._locked_until

    def wrong(self, now=None):
        with self._lock:
            self._fails += 1
            if self._fails >= MAX_FAILS:
                self._fails = 0
                self._locked_until = (now if now is not None else time.monotonic()) + LOCK_SECONDS

    def right(self):
        with self._lock:
            self._fails = 0


def token_from(cookie_header):
    """The pass in a Cookie header ('a=1; tdc=...'), or ''."""
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v.strip()
    return ""


def cookie(token, keep):
    c = "%s=%s; Path=/; HttpOnly; SameSite=Lax" % (COOKIE, token)
    return c + ("; Max-Age=%d" % KEEP_SECONDS if keep else "")


def clear_cookie():
    return "%s=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" % COOKIE
