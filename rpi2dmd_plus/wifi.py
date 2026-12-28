"""Wi-Fi with NetworkManager: the TurboDMD-Colour-Setup hotspot, the 3-minute fallback, and Wi-Fi
details from a text file on the card's Windows-readable boot partition.

- No known Wi-Fi (or Wi-Fi missing for 3 minutes): open hotspot "TurboDMD-Colour-Setup"; joining it
  opens the setup page (all web addresses lead to it). It closes when the Wi-Fi returns.
- Force it: the button under Wi-Fi settings, Network, or an empty file called "wifi-setup" (any extension)
  on the boot partition.
- turbodmd-wifi.txt on the boot partition (rpi2dmd-wifi.txt, its name before 2.7.0, still works) (lines "ssid=...", "password=...", "country=GB")
  adds that network, then the password is wiped from the file.
No Wi-Fi password is ever built into the software.
"""
import os
import re
import threading
import time

from .system import run

HOTSPOT = "TurboDMD-Colour-Setup"
CON_NAME = "rpi2dmd-setup-hotspot"
AP_ADDR = "10.42.0.1"
FALLBACK_S = 180
BOOT_DIRS = ["/boot/firmware", "/boot"]


def nmcli(*args, timeout=30):
    return run(["nmcli"] + list(args), timeout)


def have_nm():
    return nmcli("-t", "general", "status", timeout=5)[0] == 0


def connected():
    code, out = nmcli("-t", "-f", "TYPE,STATE,CONNECTION", "device", timeout=5)
    for line in out.splitlines():
        p = line.split(":")
        if len(p) >= 3 and p[0] in ("wifi", "ethernet") and p[1] == "connected" and p[2] != CON_NAME:
            return True
    return False


def scan():
    """Visible networks, strongest first: [(ssid, signal %, secured)]."""
    nmcli("device", "wifi", "rescan", timeout=15)
    code, out = nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", timeout=15)
    best = {}
    for line in out.splitlines():
        parts = re.split(r"(?<!\\):", line)
        if len(parts) < 3 or not parts[0]:
            continue
        ssid = parts[0].replace("\\:", ":")
        try:
            sig = int(parts[1])
        except ValueError:
            sig = 0
        if ssid not in best or best[ssid][0] < sig:
            best[ssid] = (sig, parts[2] not in ("", "--"))
    return sorted([(k, v[0], v[1]) for k, v in best.items()], key=lambda x: -x[1])


def saved_networks():
    code, out = nmcli("-t", "-f", "NAME,TYPE", "connection", "show", timeout=10)
    return [l.split(":")[0] for l in out.splitlines() if ":802-11-wireless" in l and not l.startswith(CON_NAME)]


def connect(ssid, password, timeout=45):
    args = ["device", "wifi", "connect", ssid]
    if password:
        args += ["password", password]
    code, out = nmcli(*args, "ifname", "wlan0", timeout=timeout)
    return code == 0, re.sub(r"password\s+\S+", "password ***", out)


def set_country(cc):
    if re.fullmatch(r"[A-Z]{2}", cc or ""):
        run(["raspi-config", "nonint", "do_wifi_country", cc], 30)


def start_hotspot():
    nmcli("connection", "delete", CON_NAME, timeout=10)
    code, out = nmcli("connection", "add", "type", "wifi", "ifname", "wlan0", "con-name", CON_NAME,
                      "autoconnect", "no", "ssid", HOTSPOT, "802-11-wireless.mode", "ap",
                      "802-11-wireless.band", "bg", "ipv4.method", "shared",
                      "ipv4.addresses", AP_ADDR + "/24", "ipv6.method", "disabled")
    if code != 0:
        return False, out
    code, out = nmcli("connection", "up", CON_NAME, timeout=30)
    return code == 0, out


def stop_hotspot():
    nmcli("connection", "down", CON_NAME, timeout=15)


def hotspot_active():
    code, out = nmcli("-t", "-f", "NAME", "connection", "show", "--active", timeout=5)
    return CON_NAME in out.splitlines()


def boot_file(prefix):
    for d in BOOT_DIRS:
        try:
            for f in os.listdir(d):
                if f.lower().startswith(prefix):
                    return os.path.join(d, f)
        except OSError:
            continue
    return None


class Wifi:
    def __init__(self, app):
        self.app = app
        self.ap = False
        self.forced = False
        self.lost_since = None
        self.networks = []
        self.last_error = ""
        self.available = have_nm()

    def start(self):
        if not self.available:
            self.app.log.add("NetworkManager not found: Wi-Fi setup hotspot not available")
            return
        threading.Thread(target=self._run, name="wifi", daemon=True).start()

    def open_hotspot(self, forced=True):
        self.networks = scan()             # scan first: the radio can't scan while it is the hotspot
        ok, out = start_hotspot()
        if ok:
            self.ap, self.forced = True, forced
            self.app.engine.set_setup(True, HOTSPOT, AP_ADDR)
            self.app.log.add("Wi-Fi setup hotspot %s opened" % HOTSPOT)
        else:
            self.last_error = out
            self.app.log.add("Couldn't open the hotspot: " + out[:120])
        return ok

    def close_hotspot(self):
        stop_hotspot()
        self.ap = self.forced = False
        self.app.engine.set_setup(False)
        self.app.log.add("Wi-Fi setup hotspot closed")

    def join(self, ssid, password, country=""):
        if country:
            set_country(country)
        was_ap = self.ap
        if was_ap:
            stop_hotspot()
        ok, out = connect(ssid, password)
        if ok:
            self.ap = self.forced = False
            self.app.engine.set_setup(False)
            self.app.log.add("Joined Wi-Fi " + ssid)
            self.app.engine.show_connected()
        else:
            self.last_error = out
            self.app.log.add("Couldn't join %s: %s" % (ssid, out[:120]))
            if was_ap:
                self.open_hotspot(self.forced)
        return ok, out

    def _boot_files(self):
        f = boot_file("turbodmd-wifi") or boot_file("rpi2dmd-wifi")
        if f:
            vals = {}
            try:
                with open(f) as fh:
                    for line in fh:
                        k, _, v = line.partition("=")
                        vals[k.strip().lower()] = v.strip()
            except OSError:
                vals = {}
            if vals.get("ssid") and vals.get("password", "") not in ("", "(used)"):
                ok, _ = self.join(vals["ssid"], vals["password"], vals.get("country", "").upper())
                try:   # never leave the password lying in a Windows-readable file
                    with open(f, "w") as fh:
                        fh.write("ssid=%s\npassword=(used)\ncountry=%s\n# %s\n" % (
                            vals["ssid"], vals.get("country", ""),
                            "Joined OK" if ok else "Could not join: check the Wi-Fi name and Wi-Fi password, then type the Wi-Fi password again above"))
                except OSError:
                    pass
        f = boot_file("wifi-setup")
        if f:
            try:
                os.remove(f)
            except OSError:
                pass
            if not self.ap:
                self.open_hotspot(True)

    def _run(self):
        time.sleep(20)                     # give NetworkManager time to join a saved network
        if not connected() and not self.ap:
            self.open_hotspot(False)
        while True:
            try:
                self._boot_files()
                up = connected()
                if up:
                    self.lost_since = None
                    if self.ap and not self.forced:
                        self.close_hotspot()
                else:
                    if self.lost_since is None:
                        self.lost_since = time.time()
                    if not self.ap and time.time() - self.lost_since >= FALLBACK_S:
                        self.open_hotspot(False)
                    elif self.ap and not self.forced and time.time() - self.lost_since >= FALLBACK_S + 300:
                        # every few minutes, try the saved networks again (the hotspot blocks them)
                        self.close_hotspot()
                        self.lost_since = time.time() - FALLBACK_S + 60
            except Exception as e:
                self.app.log.add("Wi-Fi watcher: %s" % e)
            time.sleep(10)
