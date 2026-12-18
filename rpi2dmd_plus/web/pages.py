"""The web pages. Every page shows the version; all but the sign-in page and the
Wi-Fi setup page (only while the setup hotspot is open) need the admin password."""
import html
import json
import os
import re
import threading
import time

from .. import APP_NAME, DEFAULT_PASSWORD, VERSION, diagnostics, fonts, gfx, note, system
from ..brightness import DAYS, fmt_hhmm, parse_hhmm
from ..live import outcode_to_place, postcode_to_place
from ..screens import PANEL_TESTS
from ..timers import parse_duration

NAV = [("/", "Home"), ("/display", "Display"), ("/features", "Features"),
       ("/files", "Files"), ("/wifi", "Wi-Fi"), ("/updates", "Updates"), ("/diag", "Diagnostics"), ("/info", "Info")]


def esc(s):
    return html.escape(str(s), quote=True)


SIGN_OUT = "<form method=post action=/logout><button class=alt>Sign out</button></form>"


def page(title, body, active="", refresh=None, bare=False):
    """bare: no menu and no Sign out button (the sign-in and Wi-Fi setup pages, and error pages)."""
    nav = "" if bare else "<nav>%s</nav>" % "".join('<a href="%s"%s>%s</a>' % (h, ' class=on' if h == active else "", n) for h, n in NAV)
    meta = '<meta http-equiv="refresh" content="%s">' % refresh if refresh else ""
    return ("<!doctype html><html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<meta name=apple-mobile-web-app-capable content=yes><meta name=theme-color content='#08090c'>"
            "<link rel=apple-touch-icon href=/apple-touch-icon.png><link rel=icon type=image/png sizes=192x192 href=/static/icon-192.png>"
            "<link rel=manifest href=/manifest.webmanifest><link rel=stylesheet href=/static/family.css><link rel=stylesheet href=/static/style.css>"
            "%s<title>%s · %s</title></head><body><header><a class=brand href=/><img src=/static/logo.png alt='TurboDMD Colour'></a>%s</header>"
            "<main><h1>%s</h1>%s<footer>%s v%s · %s%s</footer></main></body></html>") % (
        meta, esc(title), APP_NAME, nav, esc(title), body, APP_NAME, VERSION, esc(system.board_id()), "" if bare else SIGN_OUT)


MANIFEST = {
    "name": APP_NAME, "short_name": APP_NAME, "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": "#000000", "theme_color": "#08090c",
    "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"}],
}


def install_page(version):
    """Shown while a version installs: a progress bar that follows the board, through the restart."""
    body = ("""<p id=ust>Installing version %(v)s...</p>
<progress id=ubar max=100 value=0 style="width:100%%;height:1.6em"></progress>
<p><small id=uhint>The panel shows the same progress. The board restarts by itself when the new version is in place, and this page then says so. Leave it open.</small></p>
<noscript><p>Open the <a href=/updates>Updates page</a> again in a minute.</p></noscript>
<script>(function(){var from="%(now)s",st=document.getElementById("ust"),bar=document.getElementById("ubar"),gone=false,stop=false;
function end(t,cls){stop=true;st.textContent=t;if(cls)st.className=cls;bar.value=100;setTimeout(function(){location="/updates"},4000)}
function tick(){if(stop)return;
fetch("/api/update",{cache:"no-store"}).then(function(r){if(r.status==401){location="/updates";stop=true;throw 0}return r.json()}).then(function(d){
if(d.version!=from)return end("Version "+d.version+" is installed and running.","ok");
if(gone&&!d.busy)return end("The board restarted and is still on version "+d.version+". The Updates page says why.","bad-t");
if(d.busy){bar.value=d.pct||0;st.textContent=d.step=="INSTALLING"?"Installing version %(v)s...":d.step=="RESTARTING"?"Restarting...":"Downloading version %(v)s: "+(d.pct||0)+"%%"}
else if(d.error){stop=true;st.textContent="The update did not install: "+d.error;st.className="bad-t";bar.value=0;
document.getElementById("uhint").innerHTML="Nothing has changed on the board. <a href=/updates>Back to Updates</a>"}
}).catch(function(){if(stop)return;gone=true;bar.removeAttribute("value");st.textContent="Restarting. This takes about half a minute..."})}
setInterval(tick,1000);tick()})()</script>""") % {"v": esc(version), "now": esc(VERSION)}
    return page("Installing", body, "/updates")


SHOW_JS = ("var i=this.previousElementSibling;i.type=i.type=='password'?'text':'password';"
           "this.textContent=i.type=='password'?'Show':'Hide'")


def pw_field(name, label, autocomplete, size=16, placeholder=""):
    """A password box with a Show button beside it (the "eye")."""
    return ('<label class=pw>%s <span><input type=password name="%s" size=%d autocomplete=%s placeholder="%s">'
            '<button type=button class=alt onclick="%s">Show</button></span></label>') % (
        label, esc(name), size, autocomplete, esc(placeholder), SHOW_JS)


def login_page(user, msg="", warn=True):
    body = ""
    if msg:
        body += '<div class="banner%s"><b>%s</b></div>' % (" warn" if warn else "", esc(msg))
    body += ("<form method=post action=/login class=card>"
             '<label>User name <input name=username value="%s" autocomplete=username readonly size=12></label><br>'
             "%s<br>%s<br><button class=big>Sign in</button></form>"
             "<p><small>Forgotten the password? Put the card in a computer and add an empty file called <b>wifi-setup</b> to its "
             "boot partition. The board then opens the <b>TurboDMD-Colour-Setup</b> hotspot, where you set the Wi-Fi and a new "
             "password. Nothing else is lost.</small></p>") % (
        esc(user), pw_field("password", "Password", "current-password"), check("keep", True, "Keep me signed in on this device"))
    return page("Sign in", body, bare=True)


def opt(value, label, cur):
    return '<option value="%s"%s>%s</option>' % (esc(value), " selected" if str(value) == str(cur) else "", esc(label))


def select(name, items, cur, extra=""):
    """items: list of values or (value, label)."""
    out = []
    for it in items:
        v, l = it if isinstance(it, tuple) else (it, it)
        out.append(opt(v, l, cur))
    return '<select name="%s" %s>%s</select>' % (esc(name), extra, "".join(out))


def check(name, on, label):
    return '<label><input type=checkbox name="%s" value=1%s> %s</label>' % (esc(name), " checked" if on else "", label)


def text(name, value, label="", size=20, typ="text", extra=""):
    lab = "%s " % label if label else ""
    return '<label>%s<input type=%s name="%s" value="%s" size=%d %s></label>' % (lab, typ, esc(name), esc(value), size, extra)


def secret(name, is_set, label, size=24):
    ph = "set: leave blank to keep" if is_set else "not set"
    return pw_field(name, label, "new-password", size, ph) + (check(name + "__clear", False, "<small>clear</small>") if is_set else "")


def status_tag(e):
    if not e:
        return ""
    return ' <small class=%s>%s</small>' % ("ok" if e.startswith("ok") else "bad-t", esc(e))


ALIGN_NAMES = ["Top left", "Left", "Bottom left", "Top middle", "Middle", "Bottom middle", "Top right", "Right", "Bottom right"]


def routes(app):
    s = app.settings

    def form_bool(req, k):
        return req.form.get(k) == "1"

    def form_int(req, k, lo, hi, default):
        try:
            return max(lo, min(hi, int(float(req.form.get(k, default)))))
        except (TypeError, ValueError):
            return default

    def save_secret(req, changes, k):
        if req.form.get(k + "__clear") == "1":
            changes[k] = ""
        elif req.form.get(k):
            changes[k] = req.form[k]

    def preview_card():
        return ('<div class=card><img id=pv class=preview src="/preview.png" alt="What the panel shows">'
                '<div class=row><small id=showing>%s</small></div></div>'
                '<script>setInterval(function(){var i=document.getElementById("pv");'
                'i.src="/preview.png?"+Date.now()},700);'
                'setInterval(function(){fetch("/api/state").then(r=>r.json()).then(d=>{'
                'document.getElementById("showing").textContent="Showing: "+d.showing+" · brightness "+d.brightness+"%%"})},3000)</script>'
                ) % esc("Showing: " + app.engine.showing())

    def banners():
        """Things worth knowing before anything else, shown at the top of Home."""
        out = ""
        if s["admin_password"] == DEFAULT_PASSWORD:
            out += ('<div class="banner warn"><b>Change the password.</b> These pages still use the starting password, '
                    'which anyone can look up. <a href=/wifi>Change it on the Wi-Fi page</a>.</div>')
        u = app.updater
        if u.trial:
            out += ('<div class=banner><b>Version %s is on trial.</b> If it restarts in its first minute, the board '
                    'goes back to the previous version by itself.</div>') % VERSION
        elif u.available():
            out += ('<div class=banner><b>Version %s is available.</b> <a href=/updates>See what is new and install it '
                    'on the Updates page</a>.</div>') % esc(u.latest["version"])
        return out

    # ---------------- Home ----------------
    def home(req):
        if req.method == "POST":
            return do_action(req)
        sw = ""
        for k, label in (("gif_on", "GIF animations"), ("clock_on", "Clock"), ("date_on", "Date"), ("weather_screen_on", "Weather")):
            sw += ('<div class=switch><span>%s</span><input type=checkbox %s onchange="fetch(\'/action\',{method:\'POST\','
                   'headers:{\'Content-Type\':\'application/x-www-form-urlencoded\'},body:\'a=switch&k=%s&v=\'+(this.checked?1:0)})"></div>') % (
                label, "checked" if s[k] else "", k)
        anims = app.library.names()
        dl = "".join("<option value='%s'>" % esc(n) for n in anims[:6000])
        tests = "".join('<button class=alt name=t value="%s">%s</button>' % (k, esc(n)) for k, n, _e, _f in PANEL_TESTS[:5])
        paused = app.engine.paused
        body = banners() + preview_card() + """
<fieldset><legend>Send a message</legend><form method=post action=/action>
<input type=hidden name=a value=message>
<textarea name=text rows=3 style="width:100%%" maxlength=255 placeholder="Up to 3 lines of 15 letters (use | for a new line). Longer messages scroll."></textarea>
<button>Show it</button> <small>It stays for %s, then the clock comes back.</small></form>
<form method=post action=/action class=row><input type=hidden name=a value=mode>
<button class=alt name=m value=note>Show last message</button><button class=alt name=m value=dmd>Back to the clock</button></form></fieldset>
<fieldset><legend>Timer</legend><form method=post action=/action class=row><input type=hidden name=a value=timer>
<input name=dur size=8 placeholder="5 or 4:30"><input name=label size=14 placeholder="Label (optional)">
<button name=do value=start>Start</button><button class=alt name=do value=pause>Pause</button><button class=alt name=do value=stop>Stop</button></form>
<small>%s</small></fieldset>
<fieldset><legend>Live info and animations</legend>
<form method=post action=/action class=row><input type=hidden name=a value=infonow><button>Show live info now</button></form>
<form method=post action=/action class=row><input type=hidden name=a value=play>
<input name=name list=anims size=26 placeholder="Animation name or number"><datalist id=anims>%s</datalist>
<button>Play</button><button class=alt name=random value=1>Random animation</button></form>
<small>%d animations in %d folders.</small></fieldset>
<fieldset><legend>Display</legend>%s</fieldset>
<fieldset><legend>Tests</legend><form method=post action=/action><input type=hidden name=a value=test>
<button class=alt name=t value=colour>Colour test</button>%s <button class=alt name=t value=logo>Show logo</button> <a class="btn alt" href=/diag>More panel tests</a></form></fieldset>
<fieldset><legend>System</legend><form method=post action=/action class=row><input type=hidden name=a value=system>
<button class=alt name=do value=%s>%s</button>
<button class=alt name=do value=reboot onclick="return confirm('Restart the Raspberry Pi?')">Restart</button>
<button class=bad name=do value=shutdown onclick="return confirm('Shut down? You will need to switch the power off and on to start it again.')">Shut down</button>%s</form></fieldset>
""" % ("%d minutes" % s["hold_min"] if s["hold_min"] else "until you send another or go back to the clock",
       esc("Running: " + app.timers.text()) if app.timers.running() else "Big countdown digits; the last 10 seconds turn red; TIME'S UP flashes at the end.",
       dl, app.library.total, len(app.library.categories), sw, tests,
       "resume" if paused else "pause", "Resume display" if paused else "Pause display (panel dark)",
       """<button class=alt name=do value=old onclick="return confirm('Restart into the old system? To come back, SSH in and run: sudo bash /boot/rpi2dmd-switch.sh plus')">Switch to the old system</button>"""
       if system.can_switch_old() else "")
        return page("Home", body, "/")

    def do_action(req):
        a = req.arg("a")
        back = req.arg("back", "/")
        if a == "message":
            app.command("message", req.arg("text"), "web page")
        elif a == "mode":
            {"note": lambda: (app.engine.enter_note(), app.engine._arm_hold()), "dmd": app.engine.exit_note,
             "toggle": app.engine.toggle_note}.get(req.arg("m"), lambda: None)()
        elif a == "timer":
            do = req.arg("do", "start")
            if do == "stop":
                app.timers.stop()
            elif do == "pause":
                app.timers.pause()
            else:
                app.timers.start(parse_duration(req.arg("dur")), req.arg("label"))
        elif a == "infonow":
            app.engine.show_info_now()
        elif a == "play":
            if req.arg("random"):
                app.engine.play_random()
            else:
                f = app.library.find(req.arg("name"))
                if f:
                    app.engine.play(f)
        elif a == "test":
            app.engine.run_test(req.arg("t"))
        elif a == "stoptest":
            app.engine.stop_test()
        elif a == "switch":
            k = req.arg("k")
            if k in ("gif_on", "clock_on", "date_on", "weather_screen_on"):
                s.update({k: req.arg("v") == "1"})
            return {"ok": True}
        elif a == "system":
            do = req.arg("do")
            if do == "pause":
                app.engine.set_paused(True)
            elif do == "resume":
                app.engine.set_paused(False)
            elif do == "old" and system.can_switch_old():
                app.log.add("Switching to the old system from the web page")
                threading.Timer(1.5, system.switch_to_old).start()
                return page("Switching", "<p>Restarting into the old system: back in about a minute at the usual address. "
                            "To come back to %s, SSH in and run <code>sudo bash /boot/rpi2dmd-switch.sh plus</code>.</p>" % APP_NAME)
            elif do in ("reboot", "shutdown"):
                app.log.add("%s from the web page" % do.capitalize())
                threading.Timer(1.5, system.reboot if do == "reboot" else system.shutdown).start()
                return page("Bye for now", "<p>%s. This page can be closed.</p>" % (
                    "Restarting: back in about a minute" if do == "reboot" else "Shutting down: wait 20 seconds before switching off"))
        return ("redirect", back)

    # ---------------- Display settings ----------------
    def display(req):
        if req.method == "POST":
            return save_display(req)
        lib = app.library
        font_list = fonts.list_fonts(app.media_dir)
        pats = ["None"] + lib.patterns()
        bgs = ["None", "Random"] + lib.backgrounds()
        tz = s["timezone"]
        hours = '<table class=hours><tr>' + "".join(
            '<td><small>%dh</small><br>%s</td>%s' % (h, select("hb%d" % h, [(v, "%d" % v) for v in range(0, 101, 5)], s["hourly_brightness"][h] // 5 * 5),
                                                    "</tr><tr>" if h % 6 == 5 else "") for h in range(24)) + "</tr></table>"
        periods = s["periods"] + [{}] * (6 - len(s["periods"]))
        prow = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                text("ps%d" % i, p.get("start", ""), "", 5, extra="placeholder=22:00"),
                text("pe%d" % i, p.get("end", ""), "", 5, extra="placeholder=07:00"),
                text("pp%d" % i, p.get("pct", "") if p else "", "", 3, "number", "min=0 max=100") + "%",
                select("pd%d" % i, list(DAYS.items()), p.get("days", "every"))) for i, p in enumerate(periods))

        def style(kind, title):
            k = kind + "_"
            return """<fieldset><legend>%s</legend>%s %s %s<br>%s %s %s %s<br>
<label>Fill %s</label> <label>Pattern %s</label><br><label>Background %s</label> %s %s</fieldset>""" % (
                title, check(k + "on", s[k + "on"], "Show it"),
                text(k + "secs", s[k + "secs"], "Seconds", 4), text(k + "format", s[k + "format"], "Format", 10) +
                ' <small>(%%l:%%M %%p = 3:45 PM, %%H:%%M = 15:45, %%d %%b = 14 Dec)</small>',
                "<label>Font %s</label>" % select(k + "font", [(f, f.replace("builtin:", "Built-in: ").rsplit(".", 1)[0]) for f in font_list], s[k + "font"]),
                text(k + "size", s[k + "size"], "Size (px)", 3, "number", "min=5 max=64"),
                check(k + "smooth", s[k + "smooth"], "Smooth edges"),
                "<label>Position %s</label> %s %s" % (select(k + "align", list(enumerate(ALIGN_NAMES)), s[k + "align"]),
                                                     text(k + "x", s[k + "x"], "X", 3, "number"), text(k + "y", s[k + "y"], "Y", 3, "number")),
                select(k + "fill", [("pattern", "Pattern from the card"), ("colour", "Clock colour (below)")], s[k + "fill"]),
                select(k + "pattern", pats, s[k + "pattern"]), select(k + "background", bgs, s[k + "background"]),
                text("date_locale", s["date_locale"], "Language", 6) if kind == "date" else "",
                "")

        quick = "".join('<button type=button class=alt style="background:%s;color:#000" onclick="document.getElementsByName(\'colour\')[0].value=\'%s\'">%s</button>' % (v, v, esc(n)) for n, v in gfx.QUICK_PICKS.items())
        themes = s["themes"]
        body = preview_card() + """<form method=post action=/display>
<fieldset><legend>Brightness</legend>%s %s %s<br>
<label>Schedule %s</label>
<p><small>Hour by hour (as on the old system): 0 = panel off.</small></p><div class=scroll>%s</div>
<p><small>Or time periods (up to 6, may cross midnight). The first matching period wins; outside them the brightness above is used.</small></p>
<div class=scroll><table><tr><th>From</th><th>To</th><th>Brightness</th><th>Days</th></tr>%s</table></div>
<p>%s %s <small>(a message or Home Assistant lights a dark panel for this long; timers, games and tests stay visible)</small></p></fieldset>
<fieldset><legend>Colours</legend><label>Mode %s</label>
<label>Colour <input type=color name=colour value="%s"></label><label>Second colour <input type=color name=colour2 value="%s"></label><br>%s
<p><label>Live info and timers %s</label> <label>Mixed: player up <input type=color name=colour_up value="%s"></label> <label>others <input type=color name=colour_other value="%s"></label><br>
<small>Warnings (late trains, the last 10 seconds of a timer) always stay red.</small></p>
<p><label>Save these colours as a theme %s</label> <label>Use theme %s</label></p>
<p>%s <label>Night theme %s</label> %s %s</p>
<button type=submit name=a value=colourtest class=alt>Colour test (30 s)</button></fieldset>
%s %s
<fieldset><legend>What plays</legend>%s %s<br><label>Between screens %s</label><br>%s
<p><small>To choose which GIF folders play, use the tick boxes on the <a href=/files>Files</a> page.</small></p></fieldset>
<fieldset><legend>Messages (Vestaboard Note, port 7000)</legend>
%s %s <small>(0 = stays until the next one)</small><br>%s %s %s %s<br>%s <small>Put the same key in Mintyserver's board list. Blank = any key accepted.</small><br>
<label>Text colour <input type=color name=note_text_colour value="%s"></label> %s</fieldset>
<fieldset><legend>Panel (rpi-rgb-led-matrix): saving these restarts the app</legend>
<label>Panel width %s</label> <label>height %s</label> <label>Panels across %s</label> <label>Panels down %s</label><br>
<label>GPIO slowdown %s</label> <label>RGB order %s</label> <label>PWM bits %s</label> %s<br>
<label>Multiplexing %s</label> <label>Row address type %s</label> <label>Scan mode %s</label><br>
<label>GPIO mapping %s</label> %s %s %s %s<br>%s<br>%s <small>e.g. --led-panel-type=FM6126A</small></fieldset>
<button class=big>Save</button></form>""" % (
            text("brightness", s["brightness"], "Brightness %", 3, "number", "min=0 max=100"),
            check("schedule_on", s["schedule_on"], "Use a schedule"), "",
            select("schedule_mode", [("hourly", "Hour by hour"), ("periods", "Time periods")], s["schedule_mode"]),
            hours, prow,
            text("wake_pct", s["wake_pct"], "Wake to %", 3, "number"), text("wake_secs", s["wake_secs"], "for seconds", 4, "number"),
            select("colour_mode", list(gfx.COLOUR_MODES.items()), s["colour_mode"]),
            esc(gfx.rgb_hex(gfx.hex_rgb(s["colour"]))), esc(gfx.rgb_hex(gfx.hex_rgb(s["colour2"]))), quick,
            select("info_colours", [("follow", "Follow the clock colour"), ("mixed", "Mixed"), ("red", "Red only")], s["info_colours"]),
            esc(gfx.rgb_hex(gfx.hex_rgb(s["colour_up"]))), esc(gfx.rgb_hex(gfx.hex_rgb(s["colour_other"]))),
            text("theme_save", "", "", 12, extra="placeholder='name'"),
            select("theme", [("", "(none)")] + sorted(themes), s["theme"]),
            check("night_theme_on", s["night_theme_on"], "Night theme on"),
            select("night_theme", [("", "(none)")] + sorted(themes), s["night_theme"]),
            text("night_from", s["night_from"], "from", 5), text("night_to", s["night_to"], "to", 5),
            style("clock", "Clock"), style("date", "Date"),
            check("gif_on", s["gif_on"], "GIF animations"),
            text("anim_every_min", s["anim_every_min"], "one every N minutes", 3, "number", "min=0") +
            " <small>(0 = a GIF between every clock, as on the old system)</small> " +
            text("anim_speed_pct", s["anim_speed_pct"], "Speed %", 4, "number", "min=10 max=400"),
            select("transition", [(t, t.replace("-", " ").capitalize()) for t in gfx.TRANSITIONS] + [("random", "Random")], s["transition"]),
            check("weather_screen_on", s["weather_screen_on"], "Weather screen in the loop (needs Weather on the Features page)") + " " +
            text("info_secs", s["info_secs"], "Live info seconds", 4, "number"),
            text("hold_min", s["hold_min"], "Show a message for minutes", 4, "number", "min=0"), "",
            check("flip_effect", s["flip_effect"], "Flap flips"), text("flap_ms", s["flap_ms"], "ms per flap", 4, "number", "min=20 max=500"),
            text("tile_grey", s["tile_grey"], "Tile grey (0-255)", 4, "number", "min=0 max=255"), check("hinge", s["hinge"], "Hinge lines"),
            secret("api_key", bool(s["api_key"]), "Local API key"),
            esc(gfx.rgb_hex(gfx.hex_rgb(s["note_text_colour"]))),
            '<button type=submit name=a value=notetest class=alt>Show a test message</button>',
            select("panel_cols", [16, 32, 40, 64, 80, 128], s["panel_cols"]), select("panel_rows", [8, 16, 32, 64], s["panel_rows"]),
            select("panel_chain", list(range(1, 13)), s["panel_chain"]), select("panel_parallel", [1, 2, 3], s["panel_parallel"]),
            select("gpio_slowdown", list(range(0, 6)), s["gpio_slowdown"]), select("rgb_order", ["RGB", "RBG", "BRG", "BGR", "GRB", "GBR"], s["rgb_order"]),
            select("pwm_bits", list(range(1, 12)), s["pwm_bits"]),
            text("pwm_lsb_ns", s["pwm_lsb_ns"], "PWM LSB ns", 4, "number"),
            select("multiplexing", list(enumerate(["0 direct", "1 Stripe", "2 Checkered", "3 Spiral", "4 ZStripe", "5 ZnMirrorZStripe",
                                                   "6 Coreman", "7 Kaler2Scan", "8 ZStripeUneven", "9 P10-128x4-Z", "10 QiangLiQ8",
                                                   "11 InversedZStripe", "12 P10Outdoor1R1G1-1", "13 P10Outdoor1R1G1-2",
                                                   "14 P10Outdoor1R1G1-3", "15 P10CoremanMapper", "16 P8Outdoor1R1G1",
                                                   "17 FlippedStripe", "18 P10Outdoor32x16HalfScan", "19 P10Outdoor32x16QuarterScan",
                                                   "20 P3Outdoor64x64MultiplexMapper", "21 DoubleZMultiplex", "22 P4Outdoor80x40Mapper"])),
                   s["multiplexing"]),
            select("row_addr_type", list(range(0, 6)), s["row_addr_type"]), select("scan_mode", [(0, "progressive"), (1, "interlaced")], s["scan_mode"]),
            select("hardware_mapping", ["regular", "adafruit-hat", "adafruit-hat-pwm", "regular-pi1", "classic", "classic-pi1", "compute-module"], s["hardware_mapping"]),
            text("limit_refresh_hz", s["limit_refresh_hz"], "Refresh limit Hz", 4, "number"),
            check("disable_hw_pulsing", s["disable_hw_pulsing"], "No hardware pulsing"),
            check("inverse_colors", s["inverse_colors"], "Inverse colours"),
            text("fps", s["fps"], "Frames a second", 3, "number", "min=5 max=60"),
            text("pixel_mapper", s["pixel_mapper"], "Pixel mapper", 18) + " " + text("panel_type", s["panel_type"], "Panel type", 10),
            text("led_extra_options", s["led_extra_options"], "Extra options", 30))
        return page("Display", body, "/display")

    def save_display(req):
        f = req.form
        c = {}
        for k in ("schedule_on", "night_theme_on", "gif_on", "weather_screen_on", "flip_effect", "hinge",
                  "clock_on", "date_on", "clock_smooth", "date_smooth", "disable_hw_pulsing", "inverse_colors"):
            c[k] = form_bool(req, k)
        c["brightness"] = form_int(req, "brightness", 0, 100, s["brightness"])
        c["schedule_mode"] = f.get("schedule_mode", "hourly")
        c["hourly_brightness"] = [form_int(req, "hb%d" % h, 0, 100, s["hourly_brightness"][h]) for h in range(24)]
        periods = []
        for i in range(6):
            a, b = f.get("ps%d" % i, "").strip(), f.get("pe%d" % i, "").strip()
            if parse_hhmm(a) >= 0 and parse_hhmm(b) >= 0 and f.get("pp%d" % i, "") != "":
                periods.append({"start": fmt_hhmm(parse_hhmm(a)), "end": fmt_hhmm(parse_hhmm(b)),
                                "pct": form_int(req, "pp%d" % i, 0, 100, 0), "days": f.get("pd%d" % i, "every")})
        c["periods"] = periods
        c["wake_pct"] = form_int(req, "wake_pct", 1, 100, 40)
        c["wake_secs"] = form_int(req, "wake_secs", 5, 3600, 60)
        for k in ("colour_mode", "info_colours", "transition", "date_locale", "night_from", "night_to",
                  "clock_format", "date_format", "clock_font", "date_font", "clock_fill", "date_fill",
                  "clock_pattern", "date_pattern", "clock_background", "date_background",
                  "rgb_order", "hardware_mapping", "pixel_mapper", "panel_type", "led_extra_options", "theme", "night_theme"):
            if k in f:
                c[k] = f[k].strip()
        for k in ("colour", "colour2", "colour_up", "colour_other", "note_text_colour"):
            if k in f:
                c[k] = gfx.rgb_hex(gfx.hex_rgb(f[k]))
        for k, lo, hi in (("clock_size", 5, 64), ("date_size", 5, 64), ("clock_align", 0, 8), ("date_align", 0, 8),
                          ("clock_x", -255, 255), ("clock_y", -255, 255), ("date_x", -255, 255), ("date_y", -255, 255),
                          ("anim_every_min", 0, 1440), ("anim_speed_pct", 10, 400), ("hold_min", 0, 1440),
                          ("flap_ms", 20, 500), ("tile_grey", 0, 255), ("fps", 5, 60)):
            if k in f:
                c[k] = form_int(req, k, lo, hi, s[k])
        for k in ("clock_secs", "date_secs", "info_secs"):
            try:
                c[k] = max(1.0, min(3600.0, float(f.get(k, s[k]))))
            except ValueError:
                pass
        save_secret(req, c, "api_key")
        panel = {}
        for k, lo, hi in (("panel_cols", 8, 256), ("panel_rows", 8, 64), ("panel_chain", 1, 12), ("panel_parallel", 1, 3),
                          ("gpio_slowdown", 0, 5), ("pwm_bits", 1, 11), ("pwm_lsb_ns", 50, 3000), ("multiplexing", 0, 22),
                          ("row_addr_type", 0, 5), ("scan_mode", 0, 1), ("limit_refresh_hz", 0, 1000)):
            if k in f:
                panel[k] = form_int(req, k, lo, hi, s[k])
        name = f.get("theme_save", "").strip()[:20]
        if name:
            th = s["themes"]
            th[name] = {k: c.get(k, s[k]) for k in ("colour_mode", "colour", "colour2", "info_colours", "colour_up", "colour_other", "note_text_colour")}
            c["themes"] = th
            c["theme"] = name
        elif c.get("theme") and c["theme"] != s["theme"] and c["theme"] in s["themes"]:
            c.update(s["themes"][c["theme"]])        # picking a theme loads its colours
        restart_keys = [k for k in list(panel) + ["rgb_order", "hardware_mapping", "pixel_mapper", "panel_type",
                                                    "led_extra_options", "disable_hw_pulsing", "inverse_colors", "fps"]
                        if (panel.get(k, c.get(k)) is not None) and str(panel.get(k, c.get(k))) != str(s[k])]
        c.update(panel)
        s.update(c)
        a = f.get("a")
        if a == "colourtest":
            app.engine.run_test("colour")
        elif a == "notetest":
            app.engine.show_message(note.text_to_board("HELLO FROM|TURBODMD|COLOUR ♥"))
        if restart_keys and not app.simulate:
            app.log.add("Panel settings changed (%s): restarting" % ", ".join(restart_keys))
            app.updater.restart()
            return page("Restarting", "<p>The panel settings changed, so the app is restarting. This page goes back in 15 seconds.</p>",
                        refresh="15;url=/display")
        return ("redirect", "/display")

    # ---------------- Features ----------------
    def features(req):
        if req.method == "POST":
            return save_features(req)
        L = app.live
        sw = "".join('<div class=switch><span>%s%s</span>%s</div>' % (
            n, status_tag(L.err.get(k, "")) if k in L.err and s["feat_" + k] else "", check("feat_" + k, s["feat_" + k], ""))
            for k, n in (("weather", "Weather"), ("news", "News"), ("football", "Football"), ("trains", "Trains"),
                         ("countdown", "Countdown"), ("feed", "Data feed"), ("timers", "Timers")))
        body = """<form method=post action=/features>
<fieldset><legend>Feature switches</legend>%s
<p>%s %s</p></fieldset>
<fieldset><legend>Weather</legend>%s %s %s<br>%s <button class=alt name=a value=postcode>Look up</button> <small>UK postcode or district such as RG9: fills in the place for you</small><br>
%s <small>Optional. Leave blank to use Open-Meteo (free, no key).</small><br>%s</fieldset>
<fieldset><legend>News</legend>%s <small>Any RSS feed. Default: BBC News.</small></fieldset>
<fieldset><legend>Football</legend>%s %s <small>Free key from football-data.org. Team number: e.g. 57 Arsenal, 64 Liverpool, 65 Man City, 66 Man Utd, 61 Chelsea, 73 Spurs.</small></fieldset>
<fieldset><legend>Trains</legend>%s<br>%s %s %s <small>Free key from the Rail Data Marketplace (raildata.org.uk), Live Departure Board. Station codes like PAD or RDG.</small></fieldset>
<fieldset><legend>Countdown</legend>%s %s</fieldset>
<fieldset><legend>MQTT: Home Assistant and the data feed</legend>%s<br>%s %s<br>%s %s<br>
<small>Status: %s. This is the MQTT broker the board connects to: Home Assistant's Mosquitto add-on, or Mosquitto on the computer that runs Mintyserver. In Home Assistant install the Mosquitto broker add-on and the MQTT integration, and make a Home Assistant user for the board. It then appears under Settings &gt; Devices &amp; services &gt; MQTT as <b>TurboDMD Colour</b>.</small>
<p>%s<br><small>Data feed: %s. Turn on <b>Data feed</b> in the switches at the top and the board shows the readings sent to this topic (by Mintyserver, or by a Home Assistant automation) as a live info screen. The board only listens: it never asks for a reading.</small></p></fieldset>
<button class=big>Save</button></form>""" % (
            sw,
            text("info_every_min", s["info_every_min"], "Show a live info screen every", 3, "number", "min=0") + " minutes <small>(0 = only when asked)</small>",
            text("info_secs", s["info_secs"], "for seconds", 3, "number"),
            text("weather_place", s["weather_place"], "Place name", 12), text("weather_lat", s["weather_lat"], "Latitude", 8),
            text("weather_lon", s["weather_lon"], "Longitude", 8), text("weather_postcode", s["weather_postcode"], "Postcode", 8),
            secret("openweather_key", bool(s["openweather_key"]), "OpenWeather key"),
            "<label>Text colour (Mixed colours) <input type=color name=weather_text_colour value='%s'></label>" % esc(gfx.rgb_hex(gfx.hex_rgb(s["weather_text_colour"]))),
            text("news_url", s["news_url"], "Feed address", 50),
            secret("football_key", bool(s["football_key"]), "API key"), text("football_team", s["football_team"], "Team number", 5),
            secret("trains_key", bool(s["trains_key"]), "API key"), text("trains_from", s["trains_from"], "From", 4),
            text("trains_to", s["trains_to"], "To (optional)", 4), text("trains_rows", s["trains_rows"], "Rows", 2, "number", "min=1 max=8"),
            text("countdown_name", s["countdown_name"], "Name", 16), text("countdown_date", s["countdown_date"], "Date", 10, "date"),
            check("feat_mqtt", s["feat_mqtt"], "<b>Connect to the MQTT broker</b>"),
            text("mqtt_host", s["mqtt_host"], "Broker", 22), text("mqtt_port", s["mqtt_port"], "Port", 5, "number"),
            text("mqtt_user", s["mqtt_user"], "Username", 14), secret("mqtt_password", bool(s["mqtt_password"]), "Password", 14),
            esc(app.mqtt.status()),
            text("feed_prefix", s["feed_prefix"], "Feed topic", 34), esc(app.feed.status()))
        return page("Features", body, "/features")

    def save_features(req):
        f = req.form
        c = {}
        for k in ("weather", "news", "football", "trains", "countdown", "feed", "timers", "mqtt"):
            c["feat_" + k] = form_bool(req, "feat_" + k)
        c["info_every_min"] = form_int(req, "info_every_min", 0, 1440, 2)
        try:
            c["info_secs"] = max(3.0, min(600.0, float(f.get("info_secs", 10))))
        except ValueError:
            pass
        for k in ("weather_place", "weather_lat", "weather_lon", "weather_postcode", "news_url", "football_team",
                  "trains_from", "trains_to", "countdown_name", "countdown_date", "mqtt_host", "mqtt_user"):
            if k in f:
                c[k] = f[k].strip()
        c["weather_place"] = c.get("weather_place", s["weather_place"]).upper()
        c["countdown_name"] = c.get("countdown_name", s["countdown_name"]).upper()
        c["trains_from"], c["trains_to"] = c.get("trains_from", "").upper(), c.get("trains_to", "").upper()
        c["mqtt_port"] = form_int(req, "mqtt_port", 1, 65535, 1883)
        if "feed_prefix" in f:
            from ..feed import DEFAULT_PREFIX, clean_prefix
            c["feed_prefix"] = clean_prefix(f["feed_prefix"]) or DEFAULT_PREFIX
        c["trains_rows"] = form_int(req, "trains_rows", 1, 8, 3)
        if "weather_text_colour" in f:
            c["weather_text_colour"] = gfx.rgb_hex(gfx.hex_rgb(f["weather_text_colour"]))
        for k in ("openweather_key", "football_key", "trains_key", "mqtt_password"):
            save_secret(req, c, k)
        msg = ""
        if f.get("a") == "postcode" and c.get("weather_postcode"):
            pc = c["weather_postcode"]
            try:
                lat, lon, place = (postcode_to_place if len(pc.replace(" ", "")) > 4 else outcode_to_place)(pc)
                c.update(weather_lat=lat, weather_lon=lon, weather_place=place)
            except Exception as e:
                msg = "Couldn't look up %s: %s" % (pc, e)
        s.update(c)
        if msg:
            return page("Features", "<p class=bad-t>%s</p><p><a href=/features>Back</a></p>" % esc(msg), "/features")
        return ("redirect", "/features")

    # ---------------- Files ----------------
    def files(req):
        if req.method == "POST":
            if req.arg("a") == "rescan":
                app.library.scan()
            elif req.arg("a") == "folders":
                on = set(req.formlists.get("on", []))
                s.update({"gif_off": sorted(c for c in app.library.categories if c not in on)})
                app.engine.refresh()
                app.changed()
            elif req.arg("a") == "delete":
                p = os.path.realpath(os.path.join(app.media_dir, req.arg("f")))
                root = os.path.realpath(app.media_dir)
                if p.startswith(root + os.sep) and os.path.isfile(p):
                    os.remove(p)
                    app.log.add("Deleted " + req.arg("f"))
                    app.library.scan()
            return ("redirect", "/files")
        cats = sorted(app.library.categories)
        folder_opts = "".join(opt("gif/" + c, "GIFs: " + c, "") for c in cats) + opt("fonts", "Fonts and patterns", "") + \
            opt("fonts/Polices", "Fonts (Polices)", "") + opt("fonts/Background", "Backgrounds", "")
        off = set(s["gif_off"])
        rows = "".join("<tr><td><label><input type=checkbox name=on value=\"%s\"%s> %s</label></td><td>%d</td></tr>" % (
            esc(c), "" if c in off else " checked", esc(c), len(app.library.categories[c])) for c in cats)
        fl = fonts.list_fonts(app.media_dir)
        body = """
<fieldset><legend>Upload</legend>
<p>Drop files here or choose them: GIFs, fonts (.ttf), pattern and background pictures, or a .zip of them (it gets unpacked).</p>
<div class=row><label>Into %s</label> <label>or a new GIF folder <input id=newf size=14 placeholder="e.g. Christmas"></label></div>
<input type=file id=pick multiple accept=".gif,.png,.jpg,.jpeg,.ttf,.otf,.zip,.webp,.bmp">
<div id=drop class=card style="text-align:center;border-style:dashed">Drop files here</div>
<progress id=prog value=0 max=1 style=width:100%%></progress><div id=msg class=dim></div></fieldset>
<fieldset><legend>Your GIF folders (%d animations)</legend>
<form method=post action=/files><input type=hidden name=a value=folders>
<p><small>Ticked folders play. Untick a folder (for example Halloween) and its GIFs never show until you tick it again. New folders start ticked.</small></p>
<table>%s</table><button>Save</button></form>
<form method=post action=/files><input type=hidden name=a value=rescan><button class=alt>Look again</button></form>
<small>Media folder on the Pi: %s</small></fieldset>
<fieldset><legend>Fonts</legend><small>%s</small><br>
<small>Built-in fonts are free (SIL Open Font Licence). Your own fonts, like Retro Gaming, go in the fonts folder and stay on your card.</small></fieldset>
<fieldset><legend>Settings file</legend><a class="btn alt" href=/config.txt>View the settings (passwords hidden)</a></fieldset>
<script>
var q=s=>document.querySelector(s);
function dest(){var n=q('#newf').value.trim();return n?'gif/'+n.replace(/[^A-Za-z0-9 _-]/g,''):q('#dir').value}
async function send(files){var d=dest(),i=0;q('#prog').max=files.length;for(const f of files){q('#msg').textContent='Sending '+f.name+'...';
var r=await fetch('/files/upload?dir='+encodeURIComponent(d)+'&name='+encodeURIComponent(f.name),{method:'PUT',body:f});
var j=await r.json().catch(()=>({}));if(!r.ok){q('#msg').textContent=f.name+': '+(j.error||r.status);}q('#prog').value=++i}
q('#msg').textContent='Done: '+i+' file(s).';setTimeout(()=>location.reload(),1200)}
q('#pick').onchange=e=>send(e.target.files);var dr=q('#drop');dr.ondragover=e=>{e.preventDefault()};dr.ondrop=e=>{e.preventDefault();send(e.dataTransfer.files)};
</script>""" % ('<select id=dir>%s</select>' % folder_opts, app.library.total, rows or "<tr><td>No GIF folders yet</td></tr>",
                esc(app.media_dir), esc(", ".join(x.replace("builtin:", "built-in ") for x in fl)))
        return page("Files", body, "/files")

    def config_txt(req):
        d = s.public()
        return ("raw", 200, json.dumps(d, indent=1, sort_keys=True), "text/plain; charset=utf-8", {})

    # ---------------- Wi-Fi ----------------
    def wifi_page(req):
        msg = ""
        if req.method == "POST":
            a = req.arg("a")
            if a == "hotspot":
                threading.Thread(target=app.wifi.open_hotspot, args=(True,), daemon=True).start()
                return page("Wi-Fi setup", "<p>The setup hotspot <b>TurboDMD-Colour-Setup</b> is opening. This page will stop working: join "
                                           "that network on your phone and the setup page opens.</p>")
            if a == "password":
                p1, p2 = req.arg("p1"), req.arg("p2")
                if p1 != p1.strip():
                    msg = "NOT changed: the password has a space at the start or the end. Type it again without the space."
                elif len(p1) < 6:
                    msg = "NOT changed: the password needs at least 6 characters."
                elif p1 != p2:
                    msg = "NOT changed: the two passwords don't match."
                else:
                    s.update({"admin_password": p1})
                    app.sessions.forget_all()          # every device signs in again
                    app.log.add("Admin password changed")
                    return ("redirect", "/login?changed=1")
            if a == "hostname":
                name = system.set_hostname(req.arg("hostname")) if not app.simulate else req.arg("hostname")
                s.update({"hostname": name})
                msg = "The name is now %s.local" % name
            if a == "timezone":
                s.update({"timezone": req.arg("timezone")})
        ssid, dbm = system.wifi_signal()
        body = """%s<fieldset><legend>Network</legend><p>%s</p><p>IP address: <b>%s</b> · Name: <b>%s.local</b></p>
<form method=post action=/wifi><input type=hidden name=a value=hotspot>
<button class=alt onclick="return confirm('Open the setup hotspot? This page will stop working until the Wi-Fi is set again.')">Open the Wi-Fi setup hotspot</button></form>
<small>Also opens by itself if the Wi-Fi is missing for 3 minutes, or when a file called <b>wifi-setup</b> is put on the card's boot partition. Or put a file <b>rpi2dmd-wifi.txt</b> there with lines ssid=..., password=..., country=GB.</small></fieldset>
<fieldset><legend>Admin password</legend><form method=post action=/wifi><input type=hidden name=a value=password>
<p>User name: <b>%s</b></p>%s %s <button>Change</button></form>
<small>At least 6 characters. Changing it signs out every device.</small></fieldset>
<fieldset><legend>Name on the network</legend><form method=post action=/wifi><input type=hidden name=a value=hostname>%s <button class=alt>Save</button></form></fieldset>
<fieldset><legend>Time zone</legend><form method=post action=/wifi><input type=hidden name=a value=timezone>%s <button class=alt>Save</button>
<p><small>Time comes from the internet and switches between GMT and BST by itself.</small></p></form></fieldset>""" % (
            "<div class=\"banner%s\"><b>%s</b></div>" % (" warn" if msg.startswith("NOT") else "", esc(msg)) if msg else "",
            ("Wi-Fi <b>%s</b>, signal %s dBm" % (esc(ssid), dbm)) if ssid else ("Connected" if app.network_ok() else "<span class=bad-t>Not connected</span>"),
            esc(app.ip or "-"), esc(s["hostname"]), esc(s["admin_user"]),
            pw_field("p1", "New password", "new-password", 14), pw_field("p2", "Again", "new-password", 14),
            text("hostname", s["hostname"], "", 16) + ".local",
            select("timezone", system.timezones(), s["timezone"]))
        return page("Wi-Fi", body, "/wifi")

    def setup(req):
        """The page the setup hotspot leads to: pick a network, type its password."""
        msg = ""
        if req.method == "POST":
            ssid = req.arg("other").strip() or req.arg("ssid")
            pw = req.arg("password")
            admin = req.arg("admin")
            if not ssid:
                msg = "Pick a network first."
            elif admin and (len(admin) < 6 or admin != admin.strip()):
                msg = "NOT changed: the new admin password needs at least 6 characters and no space at the start or the end."
            elif admin:
                s.update({"admin_password": admin})
                app.sessions.forget_all()
                app.log.add("Admin password changed on the setup page")
            if ssid and not msg:
                threading.Thread(target=app.wifi.join, args=(ssid, pw, req.arg("country", "GB")), daemon=True).start()
                return page("Joining", "<p>Joining <b>%s</b>. The panel shows its new address in a moment. "
                                       "If it can't join, the hotspot opens again: try once more.</p>" % esc(ssid), bare=True)
        nets = "".join(opt(n, "%s (%d%%%s)" % (n, sig, "" if sec else ", open"), "") for n, sig, sec in app.wifi.networks)
        body = """%s<form method=post action=/setup class=card>
<label>Network %s</label><br><label>or type its name <input name=other size=20></label><br>
%s<br>%s<br>%s <small>(at least 6 characters; user name %s)</small><br>
<button class=big>Join</button></form>""" % (
            "<div class=\"banner warn\"><b>%s</b></div>" % esc(msg) if msg else "",
            "<select name=ssid>%s</select>" % (nets or "<option value=''>(no networks found)</option>"),
            pw_field("password", "Wi-Fi password", "off", 20), text("country", "GB", "Country", 3),
            pw_field("admin", "New admin password (leave empty to keep the one you have)", "new-password", 16), esc(s["admin_user"]))
        return page("Wi-Fi setup", body, bare=True)

    # ---------------- Updates ----------------
    def updates(req):
        u = app.updater
        if req.method == "POST":
            a = req.arg("a")
            if a == "check":
                u.check()
            elif a == "install" and u.available():
                if s["skip_version"] == u.latest["version"]:
                    s.update({"skip_version": ""})
                u.install(u.latest)
                return install_page(u.latest["version"])
            elif a == "rollback":
                if u.switch_back():
                    return page("Switching back", "<p>Switching back and restarting...</p>", refresh="20;url=/updates")
            elif a == "older":
                for r in u.older_releases():
                    if r.get("version") == req.arg("ver"):
                        if u.available():
                            s.update({"skip_version": u.latest["version"]})
                        u.install(r)
                        return install_page(r["version"])
            elif a == "unskip":
                s.update({"skip_version": ""})
            elif a == "save":
                s.update({"update_url": req.arg("url").strip(), "auto_update": form_bool(req, "auto")})
            return ("redirect", "/updates")
        parts = ["<p>This board runs version <b>%s</b>.</p>" % VERSION]
        if u.error:
            parts.append("<p class=bad-t>%s</p>" % esc(u.error))
        if u.latest:
            if u.available():
                L = u.latest
                d = u.auto_days()
                when = ("This release won't install by itself (it is new or on hold)." if d is None else
                        "It installs by itself %s (between 3 and 5 am) unless you install it now." % ("after " + L.get("auto_install_after") if d > 0 else "tonight")
                        if s["auto_update"] else "Automatic updates are off.")
                parts.append("<p class=ok>Version <b>%s</b> is available (released %s).</p><pre>%s</pre><p>%s</p>"
                             "<form method=post action=/updates><button name=a value=install>Install version %s now</button></form>" % (
                                 esc(L["version"]), esc(L.get("date", "")), esc(L.get("notes", "")), when, esc(L["version"])))
            else:
                parts.append("<p class=ok>You have the latest version (%s).</p>" % esc(u.latest["version"]))
        parts.append("<form method=post action=/updates><button class=alt name=a value=check>Check for updates</button></form>")
        back = "<fieldset><legend>Go back to an earlier version</legend>"
        if u.trial:
            back += "<p>This version is new and on trial: if it restarts in its first minute, the board goes back to the previous version by itself.</p>"
        elif u.can_switch_back():
            back += ("<form method=post action=/updates onsubmit=\"return confirm('Switch back to v%s and restart?')\">"
                     "<button class=alt name=a value=rollback>Switch back to v%s</button> <small>(instant, no download)</small></form>") % (esc(u.previous), esc(u.previous))
        else:
            back += "<p><small>There is no other version stored on the board.</small></p>"
        older = u.older_releases()
        if older:
            back += "<form method=post action=/updates>Or download %s <button class=alt name=a value=older>Install</button></form>" % select("ver", [r["version"] for r in older], "")
        if s["skip_version"]:
            back += "<p><small>Version %s won't install by itself because you went back from it. <button class=alt form=unskip>Allow it again</button></small></p>" % esc(s["skip_version"])
            back += "<form id=unskip method=post action=/updates><input type=hidden name=a value=unskip></form>"
        back += "<p><small>Installed here: %s</small></p></fieldset>" % esc(", ".join(u.installed()) or VERSION)
        parts.append(back)
        parts.append("""<fieldset><legend>Where updates come from</legend><form method=post action=/updates>
%s<br>%s <small>(between 3 and 5 am, never during a game, timer or held message)</small><br>
<button class=alt name=a value=save>Save</button></form></fieldset>
<p><small>Raspberry Pi OS security updates are installed separately by the system (unattended upgrades).</small></p>""" % (
            text("url", s["update_url"], "Update address", 50),
            check("auto", s["auto_update"], "Install updates automatically (30 days after a release comes out, or sooner once it has been confirmed as good)")))
        return page("Updates", "".join(parts), "/updates")

    # ---------------- Diagnostics ----------------
    def diag(req):
        if req.method == "POST":
            t = req.arg("t")
            if t == "stop":
                app.engine.stop_test()
            elif t:
                app.engine.run_test(t)
            return ("redirect", "/diag")
        probs = diagnostics.problems(app)
        top = "<p class=ok><b>No problems found.</b></p>" if not probs else \
            "<fieldset><legend>Things to look at</legend><ul class=problems>%s</ul></fieldset>" % "".join("<li>%s</li>" % esc(p) for p in probs)
        tests = "".join("<form method=post action=/diag style='margin:.6em 0'><button class=alt name=t value=%s>%s</button>"
                        "<br><small>You should see: %s<br>If not: %s</small></form>" % (k, esc(n), esc(e), esc(f)) for k, n, e, f in PANEL_TESTS)
        rep = diagnostics.report(app)
        subj = diagnostics.email_subject()
        body = top + preview_card() + """<fieldset><legend>Panel tests (30 seconds each)</legend>%s
<form method=post action=/diag><button name=t value=stop>Stop the test</button></form></fieldset>
<fieldset><legend>Status and recent events</legend><textarea id=rep class=mono rows=24 style="width:100%%" readonly>%s</textarea><br>
<button type=button onclick=sendRep()>Send report by email</button>
<a class="btn alt" href=/diag.txt download=turbodmd-colour-report.txt>Download report</a>
<button class=alt type=button onclick="rep.select();document.execCommand('copy')">Copy report</button><br>
<small>Send report opens your email app addressed to %s with the report filled in. It contains no passwords or keys.</small></fieldset>
<script>function sendRep(){var t=rep.value;if(t.length>1700){var i=t.indexOf('Recent events');var ev=i>0?t.substring(i):'';
t=(i>0?t.substring(0,i):t).substring(0,1100)+'\\n'+ev.substring(Math.max(0,ev.length-550))+'\\n(shortened: Download report has the full text)'}
location.href='mailto:%s?subject='+encodeURIComponent(%s)+'&body='+encodeURIComponent('Describe the problem:\\n\\n\\n\\n---- report ----\\n'+t)}</script>""" % (
            tests, esc(rep), diagnostics.SUPPORT_EMAIL, diagnostics.SUPPORT_EMAIL, esc(json.dumps(subj)))
        return page("Diagnostics", body, "/diag")

    def diag_txt(req):
        return ("raw", 200, diagnostics.report(app), "text/plain; charset=utf-8",
                {"Content-Disposition": "attachment; filename=turbodmd-colour-report.txt"})

    # ---------------- Info ----------------
    def info(req):
        body = """<div class=card><p><b>%s v%s</b> · board %s · %s</p>
<p>Full-colour LED display app for the Raspberry Pi. Free software under the GNU General Public License v3 or later:
<a href="https://github.com/Mintysoft2026/turbodmd-colour">source code on GitHub</a>.</p>
<p>Thanks to:</p><ul>
<li>Henner Zeller's <b>rpi-rgb-led-matrix</b> library (GPL-2.0-or-later), which drives the panels.</li>
<li>The original DMD clock by aje_fr and the RpiTe@m (neo-arcadia.com), whose features and look this app follows with its own code.
Its GIF packs are by eLLuiGi and RattenJager and stay on your own card.</li>
<li>Fonts: Press Start 2P (CodeMan38), Silkscreen (Jason Kottke), VT323 (Peter Hull), all SIL Open Font Licence.</li>
<li>Weather data by Open-Meteo.com (CC BY 4.0). Rail data from the Rail Data Marketplace. Football data by football-data.org.</li>
</ul></div>""" % (APP_NAME, VERSION, esc(system.board_id()), esc(system.model()))
        return page("Info", body, "/info")

    # ---------------- small JSON and picture endpoints ----------------
    def preview(req):
        return ("raw", 200, app.backend.last_png(int(req.query.get("scale", 6) or 6)), "image/png", {})

    def api_state(req):
        st = app.mqtt.state()
        st["note_mode"] = app.engine.note_mode
        st["version"] = VERSION
        return st

    return {
        "/": (home, False), "/action": (do_action, False),
        "/display": (display, False), "/features": (features, False), "/files": (files, False),
        "/files/upload": (lambda req: ("raw", 405, "Send files with PUT from the Files page", "text/plain", {}), False), "/config.txt": (config_txt, False),
        "/wifi": (wifi_page, False), "/setup": (setup, "setup"), "/updates": (updates, False),
        "/diag": (diag, False), "/diag.txt": (diag_txt, False), "/info": (info, False),
        "/preview.png": (preview, False), "/api/state": (api_state, False),
        "/api/update": (lambda req: app.updater.progress_state(), False),
    }
