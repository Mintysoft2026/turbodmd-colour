"""Diagnostics: problems in plain words, a report with no passwords or keys, and the
email link to support."""
import time

from . import APP_NAME, DEFAULT_PASSWORD, VERSION, system

SUPPORT_EMAIL = "support@mintysoft.com"


def problems(app):
    p = []
    s = app.settings
    ssid, dbm = system.wifi_signal()
    if not app.network_ok():
        p.append("Not on Wi-Fi. Check the router, or open the Wi-Fi page (or join the TurboDMD-Colour-Setup hotspot) to set it again.")
    elif dbm is not None and dbm < -80:
        p.append("The Wi-Fi signal is very weak (%d dBm). Move the board or the router closer." % dbm)
    if not system.time_synced():
        p.append("The clock hasn't got the time from the internet yet. It needs Wi-Fi with internet access." +
                 (" The clock chip on the hat is keeping time meanwhile." if system.rtc_present() else ""))
    if app.library.total == 0:
        p.append("No GIF animations found in %s/gif. Copy the gif folder from the old card (see the Files page)." % app.media_dir)
    if not app.backend.ok:
        p.append("The panel didn't start: %s" % app.backend.error)
    if app.backend.name == "preview":
        p.append("The panel library isn't installed, so nothing is drawn on the LEDs (preview only).")
    t = system.cpu_temp()
    if t is not None and t >= 75:
        p.append("The Pi is hot (%.0f°C). Give it some air; it slows down at 80°C." % t)
    _, flags = system.throttled()
    if any("under-voltage" in f for f in flags):
        p.append("The power supply voltage has dipped (%s). This is a common cause of flicker and restarts: "
                 "check the 5 V supply and its wires to the Pi." % ", ".join(f for f in flags if "under-voltage" in f))
    free, total = system.disk("/")
    if free is not None and free < 500 * 1024 * 1024:
        p.append("The card is nearly full (%d MB free)." % (free // (1024 * 1024)))
    avail, _ = system.memory()
    if avail is not None and avail < 60 * 1024 * 1024:
        p.append("Memory is low (%d MB free)." % (avail // (1024 * 1024)))
    r = system.service_restarts()
    if r:
        p.append("The app has restarted by itself %d time(s) since the Pi started (see the event log)." % r)
    if s["feat_mqtt"] and not app.mqtt.connected:
        p.append("The MQTT connection (Home Assistant and the data feed) is turned on but not connected: %s. Check the address, user name and password: Feeds in the top menu, then the last row." % app.mqtt.status())
    if s["feat_feed"] and not s["feat_mqtt"]:
        p.append("The data feed is on but the MQTT connection is off, so no readings can arrive. Switch the connection on: Feeds in the top menu, then the last row.")
    for page in ("weather", "news", "football", "trains"):
        e = app.live.err.get(page, "")
        if s["feat_" + page] and e and not e.startswith("ok"):
            p.append("%s: %s" % (page.capitalize(), e))
    if s["feat_football"] and not s["football_key"]:
        p.append("Football is on but has no football-data.org key.")
    if s["feat_trains"] and not s["trains_key"]:
        p.append("Trains is on but has no Rail Data key.")
    if app.updater.error:
        p.append("Updates: " + app.updater.error)
    if not s["api_key"]:
        p.append("No Local API key is set, so anyone on your Wi-Fi can send messages. Set one on the Display page.")
    if s["admin_password"] == DEFAULT_PASSWORD:
        p.append("The web pages still use the starting password. Change it on the Wi-Fi page.")
    return p


def report(app):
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
        app.backend.name, app.size[0], app.size[1], s["panel_chain"], s["panel_parallel"], s["panel_cols"], s["panel_rows"],
        s["gpio_slowdown"], s["pwm_bits"], s["rgb_order"], s["multiplexing"], s["row_addr_type"], app.engine.fps_measured))
    add("Brightness: %s" % app.bright.status())
    add("Colour: %s %s, info colours %s" % (s["colour_mode"], s["colour"], s["info_colours"]))
    add("GIFs: %d in %d folders (%d in rotation), media folder %s" % (
        app.library.total, len(app.library.categories), len(app.library.pool(s["gif_categories"], s["gif_off"])), app.media_dir))
    add("Showing: %s" % app.engine.showing())
    add("Local API key: %s" % ("set" if s["api_key"] else "NOT SET (accepts any key)"))
    add("Home Assistant: %s" % app.mqtt.status())
    add("Data feed: %s" % app.feed.status())
    for page in ("weather", "news", "football", "trains"):
        add("%s: %s" % (page.capitalize(), (app.live.err.get(page) or "waiting for first fetch") if s["feat_" + page] else "off"))
    add("Countdown: %s" % ("%s %s" % (s["countdown_name"], s["countdown_date"]) if s["feat_countdown"] else "off"))
    add("Updates: %s (automatic %s)" % (s["update_url"], "on" if s["auto_update"] else "off"))
    u = app.updater
    add("Last update check: %s" % (u.error or ("latest is v%s%s" % (u.latest["version"], " (available)" if u.available() else " (up to date)")
                                              if u.latest else "not checked yet")))
    add("")
    add("Recent events (newest last):")
    L += app.log.lines(60)
    text = "\n".join(L)
    # belt and braces: no secret may ever appear in a report
    for k in ("admin_password", "api_key", "openweather_key", "football_key", "trains_key", "mqtt_password"):
        v = s[k]
        if v and len(str(v)) >= 4:
            text = text.replace(str(v), "***")
    return text


def email_subject():
    return "%s %s v%s" % (APP_NAME, system.board_id(), VERSION)
