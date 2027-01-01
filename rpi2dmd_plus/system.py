"""Raspberry Pi system helpers: board ID, temperatures, power warnings, disk space, reboot."""
import os
import re
import shutil
import socket
import subprocess
import time


def run(cmd, timeout=20):
    """Run a command, return (exit code, output). Never raises."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip("\x00").strip()
    except OSError:
        return default


def serial():
    s = read("/sys/firmware/devicetree/base/serial-number")
    if not s:
        m = re.search(r"^Serial\s*:\s*([0-9a-fA-F]+)", read("/proc/cpuinfo"), re.M)
        s = m.group(1) if m else ""
    return s


def mac(iface="wlan0"):
    return read("/sys/class/net/%s/address" % iface) or read("/sys/class/net/eth0/address")


def board_id():
    """'TC-' and the last 6 characters of the Pi's serial number (or MAC address)."""
    s = re.sub(r"[^0-9A-Fa-f]", "", serial() or mac())
    return "TC-" + (s[-6:].upper() if s else "000000")


def clock_synced():
    """True once the Pi has the real time (it has no clock chip, so after a power cut it starts
    with the time it last saw until the internet time arrives)."""
    if os.path.exists("/run/systemd/timesync/synchronized"):
        return True
    if os.path.isdir("/run/systemd/timesync"):
        return False
    return time.time() > 1767225600          # another time service, or a PC: any date from 2026 on


def model():
    return read("/sys/firmware/devicetree/base/model") or "unknown (not a Raspberry Pi?)"


def cpu_temp():
    t = read("/sys/class/thermal/thermal_zone0/temp")
    try:
        return int(t) / 1000.0
    except ValueError:
        return None


THROTTLE_BITS = {
    0: "under-voltage now", 1: "CPU speed capped now", 2: "slowed down now", 3: "too hot now",
    16: "under-voltage since start-up", 17: "CPU speed capped since start-up",
    18: "slowed down since start-up", 19: "too hot since start-up",
}


def throttled():
    """(raw value, [plain words]) from the firmware's power/heat flags, or (None, [])."""
    code, out = run(["vcgencmd", "get_throttled"], 5)
    m = re.search(r"0x([0-9a-fA-F]+)", out) if code == 0 else None
    if not m:
        return None, []
    v = int(m.group(1), 16)
    return v, [w for b, w in THROTTLE_BITS.items() if v >> b & 1]


def disk(path="/"):
    try:
        u = shutil.disk_usage(path)
        return u.free, u.total
    except OSError:
        return None, None


def memory():
    info = {}
    for line in read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        try:
            info[k] = int(v.split()[0]) * 1024
        except (ValueError, IndexError):
            pass
    return info.get("MemAvailable"), info.get("MemTotal")


def uptime():
    try:
        return float(read("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        return 0.0


def fmt_secs(s):
    s = int(s)
    return "%dd %dh %dm" % (s // 86400, s // 3600 % 24, s // 60 % 60)


def service_restarts(unit="rpi2dmd-plus"):
    code, out = run(["systemctl", "show", unit, "-p", "NRestarts", "--value"], 5)
    try:
        return int(out) if code == 0 else None
    except ValueError:
        return None


def time_synced():
    code, out = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], 5)
    if code == 0:
        return out.strip() == "yes"
    return time.time() > 1.7e9


def wifi_signal():
    """(ssid, dBm) of the Wi-Fi connection, or (None, None)."""
    code, out = run(["iw", "dev", "wlan0", "link"], 5)
    if code != 0 or "Not connected" in out:
        return None, None
    ssid = re.search(r"SSID: (.+)", out)
    sig = re.search(r"signal: (-?\d+)", out)
    return (ssid.group(1).strip() if ssid else None), (int(sig.group(1)) if sig else None)


def wifi_power_save(on):
    """Let the Wi-Fi rest between messages, or keep it awake. True if the Wi-Fi took it."""
    return run(["iw", "dev", "wlan0", "set", "power_save", "on" if on else "off"], 5)[0] == 0


def hostname():
    return socket.gethostname()


def set_hostname(name):
    name = re.sub(r"[^a-z0-9-]", "", name.lower())[:30] or "turbodmd-colour"
    run(["hostnamectl", "set-hostname", name])
    try:
        hosts = read("/etc/hosts")
        hosts = re.sub(r"^127\.0\.1\.1\s+.*$", "127.0.1.1\t" + name, hosts, flags=re.M)
        if "127.0.1.1" not in hosts:
            hosts += "\n127.0.1.1\t" + name
        with open("/etc/hosts", "w") as f:
            f.write(hosts.strip() + "\n")
    except OSError:
        pass
    return name


def set_timezone(tz):
    if re.fullmatch(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+)*", tz or ""):
        run(["timedatectl", "set-timezone", tz])
        os.environ["TZ"] = tz
        time.tzset()


_zones = []


def timezones():
    if not _zones:                    # the list doesn't change while the app runs
        code, out = run(["timedatectl", "list-timezones"], 10)
        if code != 0 or not out.strip():
            return ["Europe/London", "Europe/Paris", "UTC"]
        _zones.extend(out.split())
    return list(_zones)


def reboot():
    return run(["systemctl", "reboot"])[0]


def shutdown():
    return run(["systemctl", "poweroff"])[0]


SWITCH = "/usr/local/sbin/rpi2dmd-switch"


def can_switch_old():
    """True when the old system is still on the card next to this one."""
    return os.path.exists(SWITCH) and os.path.exists("/boot/firmware/config-rpi2dmd.txt")


def switch_to_old():
    """Make the old system start next time, then restart."""
    return run(["sudo", "-n", SWITCH, "old"] if os.geteuid() else [SWITCH, "old"], timeout=30)


def rtc_present():
    return os.path.exists("/dev/rtc0")


def rtc_name():
    """The clock chip's name in capitals (DS3231), "Found" when it has none we can read, or "" with no chip."""
    if not rtc_present():
        return ""
    n = read("/sys/class/rtc/rtc0/name").split(" ")[0]
    n = re.sub(r"^rtc-", "", n)
    return n.upper() if re.fullmatch(r"[A-Za-z]{1,4}\d[\w-]*", n) else "Found"


def card_size():
    """The whole card in bytes (not only the part the system uses), or None."""
    try:
        return int(read("/sys/block/mmcblk0/size")) * 512 or None
    except ValueError:
        return disk("/")[1]


def wired():
    """True on a network cable, False on Wi-Fi, None when nothing is connected: the way out to the internet."""
    best = None
    for line in read("/proc/net/route").splitlines()[1:]:
        f = line.split()
        if len(f) > 6 and f[1] == "00000000" and f[6].isdigit() and (best is None or int(f[6]) < best[0]):
            best = (int(f[6]), f[0])
    return None if best is None else not best[1].startswith("wl")


def os_name():
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', read("/etc/os-release"), re.M)
    return m.group(1) if m else "unknown"
