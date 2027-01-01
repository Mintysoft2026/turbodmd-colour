"""Diagnostics: problems in plain words, a report with no passwords or keys, and the
email link to support."""
import json
import platform
import re
import struct
import time

from . import APP_NAME, STARTING_PASSWORDS, VERSION, system
from .settings import DEFAULTS, SECRET_KEYS

SUPPORT_EMAIL = "support@mintysoft.co.uk"


def problems(app, now=True):
    """now=False: the readings may be a few seconds old, for a page that only counts the problems."""
    p = []
    s = app.settings
    got = app.webuse.readings.take() if now else app.webuse.readings.recent()
    _ssid, dbm = got["wifi"]
    if not app.network_ok():
        p.append("Not on Wi-Fi. Check the router, or open Wi-Fi settings (or join the TurboDMD-Colour-Setup hotspot) to set it again.")
    elif dbm is not None and dbm < -80:
        p.append("The Wi-Fi signal is very weak (%d dBm). Move the board or the router closer." % dbm)
    if not got["synced"]:
        p.append("The clock hasn't got the time from the internet yet. It needs Wi-Fi with internet access." +
                 (" The clock chip on the hat is keeping time meanwhile." if system.rtc_present() else ""))
    if app.library.total == 0:
        p.append("No animations found. Add some under Settings, Animation and font manager.")
    if not app.backend.ok:
        p.append("The panel didn't start: %s" % app.backend.error)
    if app.backend.name == "preview":
        p.append("The panel library isn't installed, so nothing is drawn on the LEDs (preview only).")
    t = system.cpu_temp()
    if t is not None and t >= 75:
        p.append("The Pi is hot (%.0f°C). Give it some air; it slows down at 80°C." % t)
    _, flags = got["power"]
    if any("under-voltage" in f for f in flags):
        p.append("The power supply voltage has dipped (%s). This is a common cause of flicker and restarts: "
                 "check the 5 V supply and its wires to the Pi." % ", ".join(f for f in flags if "under-voltage" in f))
    free, total = system.disk("/")
    if free is not None and free < 500 * 1024 * 1024:
        p.append("The card is nearly full (%d MB free)." % (free // (1024 * 1024)))
    avail, _ = system.memory()
    if avail is not None and avail < 60 * 1024 * 1024:
        p.append("Memory is low (%d MB free)." % (avail // (1024 * 1024)))
    r = got["restarts"]
    if r:
        p.append("The app has restarted by itself %d time(s) since the Pi started (see the event log)." % r)
    if s["feat_feed"] and not s["mqtt_host"]:
        p.append("Mintyserver feeds have no broker address. Type it under Feeds, Mintyserver feeds, Connection information.")
    elif s["feat_mqtt"] and not app.mqtt.connected:
        p.append("Mintyserver feeds are not connected: %s. Check the broker address, broker user name and broker password: Feeds, Mintyserver feeds, Connection information." % app.mqtt.status())
    if app.ha.on() and app.ha.error:
        p.append("Home Assistant feeds: %s. Check Feeds, Home Assistant feeds, Connection information." % app.ha.error)
    for page in app.live.FETCHED:
        e = app.live.err.get(page, "")
        if app.live.feature(page) and e and not e.startswith("ok"):
            p.append("%s: %s" % (page.capitalize(), e))
    if app.live.feature("football") and not s["football_key"]:
        p.append("Football is on but has no football-data.org key.")
    if app.updater.error:
        p.append("Updates: " + app.updater.error)
    if s["admin_password"] in STARTING_PASSWORDS:
        p.append("The board password is still the starting one. Change it under Settings, Board password.")
    return p


def system_information(app):
    """The System information page: (name, value) for each line. The panels can't be asked what they
    are, so theirs come from the settings under Display panel hardware."""
    s, got = app.settings, app.webuse.readings.recent()
    gb = lambda n: "%d GB" % round(n / 1e9) if n and n >= 1e9 else "%d MB" % round(n / 1e6) if n else "Unknown"
    total = system.memory()[1]
    # Linux keeps some of the memory for itself: the size on the box is the next one up
    ram = next(("%s GB" % g if g >= 1 else "512 MB" for g in (0.5, 1, 2, 4, 8, 16) if total and total <= g * 2 ** 30), "Unknown")
    t = system.cpu_temp()
    raw, flags = got["power"]
    volts = "Unknown" if raw is None else "Low voltage now" if raw & 1 else "Low voltage since start-up" if raw >> 16 & 1 else "No low-voltage warnings"
    ssid, dbm = got["wifi"]
    wired = system.wired()
    net = "Cable" if wired else "Not connected" if wired is None else "Wi-Fi" + (" (%s dBm)" % dbm if dbm is not None else "")
    n = int(s["panel_chain"]) * int(s["panel_parallel"])
    rows = [("Raspberry Pi", re.sub(r"^Raspberry Pi ", "", system.model() or "Unknown")), ("Memory", ram),
            ("Serial number", system.serial() or "Unknown"), ("Card size", gb(system.card_size())),
            ("Temperature", "Unknown" if t is None else "%.0f\u00b0C" % t), ("Power supply", volts), ("Network", net)]
    if system.rtc_name():
        rows.append(("Clock chip", system.rtc_name()))
    return rows + [
        ("Panels", "%d, each %s x %s" % (n, s["panel_cols"], s["panel_rows"])), ("Panel wiring", "%s, %s" % (s["hardware_mapping"], s["rgb_order"])),
        ("Operating system", system.os_name()), ("System type", "%d-bit" % (struct.calcsize("P") * 8)),
        ("Kernel", platform.release()), ("Python", platform.python_version())]


# Kept by the board for itself: in the whole list, but of no use in an email
BOOKKEEPING = {"schema", "written_by", "feed_items_seen", "feed_learn_until", "urgent_done", "hostname_apply"}
EMAIL_VALUE, EMAIL_PROBLEMS, EMAIL_ALL = 150, 500, 1700      # characters: some email apps cut a long message short
# The lines of the report that go in the email
EMAIL_LINES = ("Board ID", "Version", "Pi", "Pi up for", "Start-up", "Start-up steps", "Start-up slowest", "App restarts since boot", "CPU temperature", "Power/heat flags", "SD card space",
               "Memory", "Wi-Fi", "Panel", "Animations", "Home Assistant", "Mintyserver connection", "Last update check")


def _shown(key, value):
    """A setting as the Status report shows it: no password, no key, and no part of an address that could hold one."""
    if key in SECRET_KEYS or (key not in DEFAULTS and re.search(r"pass|key|token|secret", key, re.I)):
        return "(set, hidden)" if value else "(not set)"
    if not isinstance(value, str):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    value = re.sub(r"\s+", " ", value)
    if "://" in value:
        value = re.sub(r"://[^/?#]*@", "://(hidden)@", value)
        value = re.sub(r"[?#].*", "?(hidden)", value)
    return value or "(empty)"


def export_settings(app, room=None):
    """Every setting, one line for each. With room (for the email): only those that are not as they came, in that many characters."""
    d = app.settings.snapshot()
    email = room is not None
    L = ["Settings that have been changed:" if email else "All settings:"]
    size, left_out = 0, 0
    for k in sorted(d):
        if email and (k in BOOKKEEPING or d[k] == DEFAULTS.get(k)):
            continue
        v = _shown(k, d[k])
        if email and len(v) > EMAIL_VALUE:
            v = v[:EMAIL_VALUE] + "... (shortened)"
        line = "%s: %s" % (k, v)
        if email and size + len(line) > room:
            left_out += 1
            continue
        size += len(line) + 1
        L.append(line)
    if email and not size and not left_out:
        L.append("(none)")
    if left_out:
        L.append("(%d more left out)" % left_out)
    return "\n".join(L) + "\n"


def report(app):
    """The whole Status report: how the board is doing, what happened lately, then every setting."""
    return status(app) + "\n\n" + export_settings(app)


def email_report(app, probs):
    """The report cut down for an email: the problems, the main readings, and as many of the changed settings as fit."""
    L, size = [], 0
    for p in probs:
        if size + len(p) > EMAIL_PROBLEMS:
            L.append("- (more on the page)")
            break
        size += len(p)
        L.append("- " + p)
    text = _no_secrets(app, "\n".join(["Problems found:"] + L if L else ["No problems found"])) + "\n\n"
    for line in status(app).split("\n\nRecent events")[0].splitlines():
        if line.split(":")[0].split(",")[0] in EMAIL_LINES:
            text += line[:EMAIL_VALUE] + "\n"
    end = "\n(This is a short version. Download on the Status report page has everything.)\n"
    return text + "\n" + export_settings(app, max(0, EMAIL_ALL - len(text) - len(end) - 60)) + end


def status(app):
    s = app.settings
    L = []
    add = L.append
    add("%s diagnostics" % APP_NAME)
    add("Board ID: %s" % system.board_id())
    add("Version: v%s" % VERSION)
    add("Network name: %s.local" % s["hostname"])
    add("Pi: %s" % system.model())
    add("Time: %s%s" % (time.strftime("%Y-%m-%d %H:%M:%S %Z"), "" if system.time_synced() else " (NOT synced with internet time)"))
    add("Hardware clock chip: %s" % ("found" if system.rtc_present() else "not found"))
    add("Pi up for: %s, app up for: %s" % (system.fmt_secs(system.uptime()), system.fmt_secs(time.time() - app.started)))
    L += app.startup_times.short()
    r = system.service_restarts()
    add("App restarts since boot: %s" % ("unknown" if r is None else r))
    t = system.cpu_temp()
    add("CPU temperature: %s" % ("%.1f°C" % t if t is not None else "unknown"))
    raw, flags = system.throttled()
    add("Power/heat flags: %s" % ("unknown" if raw is None else ("0x%x " % raw) + (", ".join(flags) if flags else "all fine")))
    free, total = system.disk("/")
    if free is not None:
        add("SD card space: %d MB free of %d MB" % (free // 2 ** 20, total // 2 ** 20))
    mfree, mtotal = system.memory()
    if mfree is not None:
        add("Memory: %d MB free of %d MB" % (mfree // 2 ** 20, mtotal // 2 ** 20))
    ssid, dbm = system.wifi_signal()
    add("Wi-Fi: %s" % (("%s, signal %s dBm, IP %s" % (ssid, dbm, app.ip)) if ssid else
                       ("connected (wired), IP %s" % app.ip if app.network_ok() else "NOT CONNECTED")))
    add("Setup hotspot: %s" % ("OPEN" if app.wifi.ap else "off"))
    add("Update trial: %s" % ("this version is new and not yet confirmed" if app.updater.trial else "confirmed"))
    add("Previous version: %s" % (app.updater.previous or "none"))
    add("Panel: %s, %dx%d (%d x %d panels of %dx%d), slowdown %s, PWM %s bits, %s, multiplexing %s, row type %s, %.0f fps" % (
        "preview only" if app.backend.name == "preview" else "LED panels", app.size[0], app.size[1], s["panel_chain"], s["panel_parallel"], s["panel_cols"], s["panel_rows"],
        s["gpio_slowdown"], s["pwm_bits"], s["rgb_order"], s["multiplexing"], s["row_addr_type"], app.engine.fps_measured))
    if s["panel_swap"] or s["panel_picture"] != "normal":
        add("Panels: %s, picture %s" % ("swapped over" if s["panel_swap"] else "in order", s["panel_picture"]))
    add("Brightness: %s" % app.bright.status())
    add("Colour: %s %s" % (s["colour_mode"], s["colour"]))
    add("Animations: %d in %d folders (%d in rotation)" % (
        app.library.total, len(app.library.categories), len(app.library.pool(s["gif_categories"], s["gif_off"]))))
    add("Showing: %s" % app.engine.showing())
    add("Home Assistant: %s" % app.ha.status())
    add("Mintyserver connection: %s" % app.mqtt.status())
    add("Data feed: %s" % app.feed.status())
    for page in app.live.FETCHED:
        add("%s: %s" % (page.capitalize(), (app.live.err.get(page) or "waiting for first fetch") if app.live.feature(page) else "off"))
    add("Countdown: %s" % ("%s %s" % (s["countdown_name"], s["countdown_date"]) if s["feat_countdown"] else "off"))
    add("Spotify: %s" % app.spotify.status())
    add("Sonos: %s" % app.sonos.status())
    add("Updates: %s (automatic %s)" % (s["update_url"], "on" if s["auto_update"] else "off"))
    u = app.updater
    add("Last update check: %s" % (u.error or ("latest is v%s%s" % (u.latest["version"], " (available)" if u.available() else " (up to date)")
                                              if u.latest else "not checked yet")))
    add("")
    L += app.startup_times.full()
    add("")
    add("Recent events (newest last):")
    L += app.log.lines(60)
    return _no_secrets(app, "\n".join(L))


def _no_secrets(app, text):
    """Belt and braces: no secret may ever appear in a report. (Not for the list of settings, which hides them itself:
    a password that is also an ordinary word would show as a gap there.)"""
    s = app.settings
    for k in sorted(SECRET_KEYS):
        v = s[k]
        if v and len(str(v)) >= 4 and v not in STARTING_PASSWORDS:      # a starting password is no secret (and is part of the product's name)
            text = text.replace(str(v), "***")
    return text


def email_subject():
    return "%s %s v%s" % (APP_NAME, system.board_id(), VERSION)
