"""App updates, the Raspberry Pi way (same rules as the Runboard):

- latest.json on the project's GitHub Pages site says which version is newest, when it may
  install by itself (auto_install_after: release + 30 days, or null while on hold) and
  lists every earlier release (previous) for going back.
- Each version is installed in its own folder, /opt/rpi2dmd-plus/versions/X.Y.Z, and a
  "current" link points at the one that runs. Switching back = moving the link.
- Packages are checked against their SHA-256 and their signature before installing, so a
  tampered file is refused.
- A new version starts "on trial": if it restarts before it has run for a minute, or can't
  reach the network within 5 minutes, it goes back to the previous version by itself
  (guard.sh does the first, this module the second).
- Settings live in /var/lib/rpi2dmd-plus, outside the version folders, so updates never touch them.
  A copy of the settings is kept from just before each version first ran
  (settings.before-X.Y.Z.json); "Revert" puts that copy back, so the older version finds the
  settings it knew (2.6.0).
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request

from . import PRODUCT, VERSION, system
from .system import read, run

ROOT = "/opt/rpi2dmd-plus"
UNIT_FILE = "/etc/systemd/system/rpi2dmd-plus.service"
CHECK_EVERY_S = 3600           # 2.7.0: hourly (was every 6 hours), so an urgent release arrives within the hour
KEY_FILE = os.path.join(os.path.dirname(__file__), "release_key.pem")
KEEP_VERSIONS = 3          # the running one and the 2 before it
TMP_PREFIX = "rpi2dmd-update-"


def cmp_version(a, b):
    def parts(v):
        return [int(x) for x in re.findall(r"\d+", str(v))] or [0]
    pa, pb = parts(a), parts(b)
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    return (pa > pb) - (pa < pb)


def product_ok(d):
    """True if a feed or a release entry is for this product. Feeds made before 2.0.0 carry
    no product name and are accepted; a feed that names another product is refused."""
    return not isinstance(d, dict) or d.get("product") in (None, "", PRODUCT)


def days_until(date_str, today=None):
    """Days until YYYY-MM-DD (0 or less = due), or None if not set (release on hold)."""
    if not date_str:
        return None
    try:
        d = datetime.date.fromisoformat(str(date_str)[:10])
    except ValueError:
        return None
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    return (d - today).days


def summary_lines(notes, most=4):
    """What the Updates page lists for a release: at most four short lines, and whether
    "and other changes" goes underneath. The feed gives one line per change."""
    lines = [re.sub(r"^[-*\u2022]\s*", "", ln).strip() for ln in str(notes or "").splitlines()]
    lines = [ln for ln in lines if ln]
    more = any(ln.lower().rstrip(".") == "and other changes" for ln in lines)
    lines = [ln for ln in lines if ln.lower().rstrip(".") != "and other changes"]
    if len(lines) == 1 and len(lines[0]) > 60:          # a feed from before 2.6.0: one long line
        lines = [x.strip() for x in lines[0].split(";") if x.strip()]
    short = [ln if len(ln) <= 60 else ln[:57].rsplit(" ", 1)[0] + "..." for ln in lines[:most]]
    return short, more or len(lines) > most


def snapshot_path(settings_path, version):
    base = settings_path[:-5] if settings_path.endswith(".json") else settings_path
    return "%s.before-%s.json" % (base, version)


# Kept from the newer settings when the older ones are put back: what you need to reach the board.
KEEP_ON_REVERT = ("admin_user", "admin_password", "hostname", "timezone")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_signature(path, sig_path, key_file=KEY_FILE):
    """Ed25519 signature check with openssl. True if good."""
    code, out = run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", key_file, "-rawin",
                     "-in", path, "-sigfile", sig_path], 60)
    return code == 0 and "Success" in out


def safe_extract(tar_path, dest):
    with tarfile.open(tar_path, "r:gz") as t:
        for m in t.getmembers():
            p = os.path.normpath(os.path.join(dest, m.name))
            if not p.startswith(os.path.normpath(dest) + os.sep) and p != os.path.normpath(dest):
                raise ValueError("unsafe path in package: " + m.name)
            if m.issym() or m.islnk():
                raise ValueError("links are not allowed in packages")
        t.extractall(dest)


class Updater:
    def __init__(self, app, root=ROOT):
        self.app = app
        self.root = root
        self.state_dir = app.state_dir
        self.latest = None          # parsed latest.json
        self.error = ""
        self.checked_at = 0
        self.tried_at = 0
        self._checking = threading.Lock()
        self.busy = False
        self.progress = None
        self.last_auto_try = 0
        self.checkin_at = 0         # when this board last told the update service its ID and version
        self.trial = self._read_trial()
        self.clean_temp()
        self.clean_stage()
        self.previous = self._state().get("previous", "")

    # ---- state files ----
    def _state_path(self):
        return os.path.join(self.state_dir, "update-state.json")

    def _state(self):
        try:
            with open(self._state_path()) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_state(self, **kw):
        st = self._state()
        st.update(kw)
        with open(self._state_path(), "w") as f:
            json.dump(st, f)

    def _trial_path(self):
        return os.path.join(self.state_dir, "trial")

    def _read_trial(self):
        vals = {}
        try:
            with open(self._trial_path()) as f:
                for line in f:
                    k, _, v = line.strip().partition("=")
                    vals[k] = v
        except OSError:
            return None
        return vals if vals.get("version") == VERSION else None

    # ---- installed versions ----
    def installed(self):
        try:
            return sorted((v for v in os.listdir(os.path.join(self.root, "versions")) if re.fullmatch(r"\d+(\.\d+){1,3}", v)), key=lambda v: [int(x) for x in re.findall(r"\d+", v)], reverse=True)
        except OSError:
            return []

    def can_switch_back(self):
        return bool(self.previous and self.previous != VERSION and
                    os.path.isdir(os.path.join(self.root, "versions", self.previous)) and not self.trial)

    # ---- checking ----
    def check(self):
        url = self.app.settings["update_url"]
        before, self.error = self.error, ""
        if not url:
            self.error = "no update address set"
            return False
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TurboDMD-Colour/" + VERSION, "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.load(r)
            if not isinstance(d.get("version"), str) or not isinstance(d.get("package"), str):
                raise ValueError("not in the expected format")
            if not product_ok(d):
                raise ValueError("that address is for a different product (%s), not %s" % (d.get("product"), PRODUCT))
            if not self.latest or self.latest["version"] != d["version"]:     # the update page checks every 30 seconds
                self.app.log.add("Update check: latest is v%s" % d["version"])
            self.latest = d
            self.checked_at = time.time()
            return True
        except Exception as e:
            self.error = "could not read %s: %s" % (url, e)
            if self.error != before:
                self.app.log.add("Update check: " + self.error)
            return False

    def check_now(self, fresh_s=20):
        """For the Firmware update page: a check, unless one was made a moment ago or a version is installing."""
        with self._checking:
            if not self.busy and time.time() - self.tried_at >= fresh_s:
                self.tried_at = time.time()
                self.check()

    def available(self):
        return bool(self.latest and cmp_version(self.latest["version"], VERSION) > 0)

    def older_releases(self):
        if not self.latest:
            return []
        return [p for p in self.latest.get("previous") or [] if p.get("version") != VERSION and product_ok(p)]

    def missed_earlier(self):
        """True when the newest version is not the only one this board has missed. Counted from the
        releases the feed lists, because a version number can be skipped. The newest holds them all."""
        return self.available() and any(cmp_version(p.get("version"), VERSION) > 0 and
                                        cmp_version(p.get("version"), self.latest["version"]) < 0 for p in self.older_releases())

    def auto_days(self):
        return days_until(self.latest.get("auto_install_after")) if self.latest else None

    def auto_due(self):
        s = self.app.settings
        if not (s["auto_update"] and self.available()):
            return False
        d = self.auto_days()
        if d is None or d > 0 or self.latest["version"] == s["skip_version"]:
            return False
        if not 3 <= time.localtime().tm_hour < 5:
            return False
        return not self.app.engine.busy() and not self.busy

    def urgent_due(self):
        """An "urgent" release (release-notes/urgent.txt) is installed as soon as it is seen: at
        any hour, whatever the automatic-update choice, and even if this version was reverted
        from before. It is forced once only: a Revert afterwards sticks. A version on hold is
        never marked urgent by the release workflow."""
        s = self.app.settings
        if not (self.available() and self.latest.get("urgent") is True):
            return False
        if s["urgent_done"] == self.latest["version"]:
            return False
        return not self.busy and not self.trial

    def check_in(self):
        """Once a day: this board's ID, product, version and whether it uses Home Assistant, sent to
        the address the update feed gives ("checkin"). Nothing else is sent, and a failure changes nothing."""
        url = (self.latest or {}).get("checkin")
        if not isinstance(url, str) or not url.startswith("https://"):
            return False
        try:
            body = json.dumps({"id": system.board_id(), "product": PRODUCT, "version": VERSION,
                               "ha": self.app.ha.on()}).encode()
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "User-Agent": "TurboDMD-Colour/" + VERSION})
            with urllib.request.urlopen(req, timeout=15) as r:
                r.read(200)
            return True
        except Exception:
            return False

    # ---- installing ----
    def install(self, rel):
        """rel: {"version", "package", "sha256", "sig"}. Runs in the background; restarts the app."""
        if self.busy:
            return False
        self.busy = True
        self.error = ""
        self.progress = {"pct": 0, "step": "UPDATING..."}
        threading.Thread(target=self._install, args=(rel,), name="install", daemon=True).start()
        return True

    def _progress(self, pct, msg="UPDATING..."):
        self.progress = {"pct": int(pct), "step": msg}      # for the web page's progress bar
        self.app.engine.set_progress(pct, msg)

    def progress_state(self):
        """What the Updates page shows while a version installs."""
        from . import VERSION
        p = self.progress if self.busy else None
        return {"version": VERSION, "busy": bool(self.busy), "pct": p["pct"] if p else None,
                "step": p["step"] if p else "", "error": self.error or ""}

    def _install(self, rel):
        v = str(rel.get("version", ""))
        tmp = None
        try:
            if not re.fullmatch(r"\d+(\.\d+){1,3}", v):
                raise ValueError("bad version number")
            if not product_ok(rel):
                raise ValueError("that package is for a different product (%s)" % rel.get("product"))
            self.app.log.add("Installing v%s" % v)
            self._progress(0)
            self.clean_temp()
            tmp = tempfile.mkdtemp(prefix=TMP_PREFIX, dir=self.state_dir)
            pkg = os.path.join(tmp, "pkg.tar.gz")
            self._download(rel["package"], pkg)
            if rel.get("sha256") and sha256_file(pkg) != rel["sha256"].lower():
                raise ValueError("the download is damaged (checksum doesn't match)")
            if os.path.exists(KEY_FILE):
                if not rel.get("sig"):
                    raise ValueError("the release isn't signed")
                sig = os.path.join(tmp, "pkg.sig")
                self._download(rel["sig"], sig, progress=False)
                if not verify_signature(pkg, sig):
                    raise ValueError("the signature doesn't match: package refused")
            self._progress(100, "INSTALLING")
            self.install_package(pkg, v)
            shutil.rmtree(tmp, ignore_errors=True)
            self._progress(100, "RESTARTING")
            time.sleep(1)
            self.restart()
        except Exception as e:
            self.error = "update failed: %s" % e
            self.app.log.add("Update to v%s failed: %s" % (v, e))
            self.app.engine.set_progress(None)
            self.busy = False
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)    # don't leave a half download on the card
            self.clean_stage()

    def clean_temp(self):
        """Remove download folders left behind by an update that failed or was cut off."""
        try:
            names = os.listdir(self.state_dir)
        except OSError:
            return
        for n in names:
            if n.startswith(TMP_PREFIX):
                shutil.rmtree(os.path.join(self.state_dir, n), ignore_errors=True)

    def clean_stage(self):
        """Remove half-unpacked versions (versions/.new-*)."""
        vdir = os.path.join(self.root, "versions")
        try:
            names = os.listdir(vdir)
        except OSError:
            return
        for n in names:
            if n.startswith(".new-"):
                shutil.rmtree(os.path.join(vdir, n), ignore_errors=True)

    def _download(self, url, dest, progress=True):
        req = urllib.request.Request(url, headers={"User-Agent": "TurboDMD-Colour/" + VERSION})
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress and total:
                    self._progress(min(99, got * 100 // total))

    def install_package(self, pkg, version):
        """Unpack into versions/<version>, make it current on trial, keep the old one."""
        vdir = os.path.join(self.root, "versions")
        os.makedirs(vdir, exist_ok=True)
        stage = tempfile.mkdtemp(prefix=".new-", dir=vdir)
        safe_extract(pkg, stage)
        inner = [d for d in os.listdir(stage) if os.path.isdir(os.path.join(stage, d))]
        src = os.path.join(stage, inner[0]) if len(inner) == 1 and not os.path.isdir(os.path.join(stage, "rpi2dmd_plus")) else stage
        if not os.path.isdir(os.path.join(src, "rpi2dmd_plus")):
            raise ValueError("package has no app in it")
        target = os.path.join(vdir, version)
        if os.path.isdir(target):
            shutil.rmtree(target)
        os.rename(src, target)
        shutil.rmtree(stage, ignore_errors=True)
        hook = os.path.join(target, "deploy", "post-install.sh")
        if os.path.exists(hook):
            code, out = run(["bash", hook, target], 1800)
            if code != 0:
                raise RuntimeError("post-install step failed: " + out[-200:])
        self.switch_to(version, trial=True)
        self.prune()

    def switch_to(self, version, trial=False):
        cur = os.path.join(self.root, "current")
        old = os.path.basename(os.path.realpath(cur)) if os.path.exists(cur) else ""
        link = cur + ".new"
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(os.path.join("versions", version), link)
        os.replace(link, cur)
        guard = os.path.join(self.root, "versions", version, "deploy", "guard.sh")
        if os.path.exists(guard):
            shutil.copy(guard, os.path.join(self.root, "guard.sh"))
            os.chmod(os.path.join(self.root, "guard.sh"), 0o755)
        # each version starts the way it was made to: going back also puts the earlier service file back
        unit = os.path.join(self.root, "versions", version, "deploy", "rpi2dmd-plus.service")
        if os.path.exists(unit) and os.path.exists(UNIT_FILE) and read(unit) != read(UNIT_FILE):
            shutil.copy(unit, UNIT_FILE + ".new")
            os.replace(UNIT_FILE + ".new", UNIT_FILE)
            run(["systemctl", "daemon-reload"], 60)
        if old and old != version:
            self._save_state(previous=old)
        if trial and old != version:
            with open(self._trial_path(), "w") as f:
                f.write("version=%s\nprevious=%s\nstarts=0\nat=%d\n" % (version, old, time.time()))
        else:
            try:
                os.remove(self._trial_path())
            except OSError:
                pass

    def prune(self):
        keep = set(self.installed()[:KEEP_VERSIONS])
        cur = os.path.basename(os.path.realpath(os.path.join(self.root, "current")))
        keep |= {cur, self._state().get("previous", "")}
        for v in self.installed():
            if v not in keep:
                shutil.rmtree(os.path.join(self.root, "versions", v), ignore_errors=True)

    def switch_back(self):
        if not self.can_switch_back():
            self.error = "the previous version is no longer on the board"
            return False
        self.app.settings.update({"skip_version": VERSION})   # don't auto-install this one again
        self.restore_settings()
        self.switch_to(self.previous, trial=False)
        self.app.log.add("Reverting to v%s" % self.previous)
        self.restart()
        return True

    def restore_settings(self):
        """Put back the settings as they were just before this version first ran, so the
        older version starts with settings it understands. Returns True if a copy was there."""
        st = self.app.settings
        snap = snapshot_path(st.path, VERSION)
        try:
            with open(snap) as f:
                old = json.load(f)
            if not isinstance(old, dict):
                raise ValueError("not settings")
        except (OSError, ValueError):
            self.app.log.add("No copy of the earlier settings: they are left as they are")
            return False
        for k in KEEP_ON_REVERT:
            old[k] = st[k]
        old["skip_version"] = VERSION
        st.replace_and_freeze(old)
        self.app.log.add("Settings put back as they were before v%s" % VERSION)
        return True

    def restart(self):
        self.app.log.add("Restarting the app")
        subprocess.Popen(["systemctl", "--no-block", "restart", "rpi2dmd-plus"])

    # ---- trial and background checks ----
    def service(self):
        """Called every few seconds by the app."""
        if self.trial:
            up = time.time() - self.app.started
            healthy = self.app.web_ok and self.app.engine.running and (self.app.network_ok() or self.app.wifi.ap)
            if up >= 60 and healthy and self.app.network_ok():
                try:
                    os.remove(self._trial_path())
                except OSError:
                    pass
                self.trial = None
                self.app.log.add("New version v%s confirmed" % VERSION)
            elif up >= 300 and not self.app.network_ok():
                prev = self.trial.get("previous")
                self.app.log.add("New version can't reach the network: going back to v%s" % prev)
                if prev and os.path.isdir(os.path.join(self.root, "versions", prev)):
                    self.app.settings.update({"skip_version": VERSION})
                    self.restore_settings()
                    self.switch_to(prev)
                    self.restart()
                self.trial = None
        if time.time() - self.checked_at > CHECK_EVERY_S and self.app.network_ok() and not self.busy:
            self.checked_at = time.time()
            threading.Thread(target=self.check, daemon=True).start()
        if self.latest and time.time() - self.checkin_at > 86400 and self.app.network_ok():
            self.checkin_at = time.time()
            threading.Thread(target=self.check_in, daemon=True).start()
        if self.urgent_due():
            self.app.settings.update({"urgent_done": self.latest["version"]})
            self.app.log.add("Urgent update to v%s" % self.latest["version"])
            self.install(self.latest)
            return
        if self.auto_due() and time.time() - self.last_auto_try > 3600:
            self.last_auto_try = time.time()
            self.app.log.add("Automatic update to v%s" % self.latest["version"])
            self.install(self.latest)
