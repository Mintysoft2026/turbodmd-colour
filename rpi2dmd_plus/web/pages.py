"""The web pages. Every page shows the version; all but the sign-in page and the
Wi-Fi setup page (only while the setup hotspot is open) need the board password."""
import html
import json
import os
import threading

from .. import APP_NAME, VERSION, WHATS_NEW, system
from ..diagnostics import SUPPORT_EMAIL
from ..brightness import LEVELS, TIMES, fmt_hhmm, parse_hhmm

# 2.9.0: four tabs at the bottom of the screen; every other page is reached from a row on Home or Settings
NAV = [("/", "Home", "home"), ("/settings", "Settings", "cog"), ("/updates", "Firmware<br>update", "down"), ("/info", "About", "info")]


def esc(s):
    return html.escape(str(s), quote=True)


SIGN_OUT = "<form method=post action=/logout id=sout></form>"        # its button is in the page's own bar (form=sout)


def page(title, body, active="", refresh=None, bare=False, one=False, heading=True):
    """bare: no menu (the sign-in and Wi-Fi setup pages, and error pages). Sign out is on the Board password page."""
    from .feeds_pages import svg
    nav = "" if bare else "<nav>%s</nav>" % "".join('<a href="%s"%s>%s<span>%s</span></a>' % (
        h, ' class=on' if h == active else "", svg(i), n) for h, n, i in NAV)
    meta = '<meta http-equiv="refresh" content="%s">' % refresh if refresh else ""
    return ("<!doctype html><html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<meta name=apple-mobile-web-app-capable content=yes><meta name=theme-color content='#08090c'>"
            "<link rel=apple-touch-icon href=/apple-touch-icon.png><link rel=icon type=image/png sizes=192x192 href=/static/icon-192.png>"
            "<link rel=manifest href=/manifest.webmanifest><link rel=stylesheet href=/static/family.css?v=%s><link rel=stylesheet href=/static/style.css?v=%s><script src=/static/tabs.js?v=%s></script>"
            "%s<title>%s · %s</title></head><body%s>%s<header><a class=brand href=/><img src=/static/logo.webp?v=%s width=720 height=240 style='aspect-ratio:3/1' alt='TurboDMD Colour'></a></header>"
            "<main>%s%s<footer>%s v%s · %s</footer></main>%s</body></html>") % (
        VERSION, VERSION, VERSION, meta, esc(title), APP_NAME, " class=one" if one else "", splash_html(), VERSION, "<h1>%s</h1>" % esc(title) if heading else "", body, APP_NAME, VERSION, esc(system.board_id()), nav)


FONT_NAMES = {"builtin:PressStart2P-Regular.ttf": "Arcade", "builtin:Silkscreen-Regular.ttf": "Silkscreen", "builtin:VT323-Regular.ttf": "Terminal"}
SPLASH = {"settings": None}       # set by routes(): the splash screen reads its two settings from here


def splash_html():
    """Black, the logo across nine tenths of the screen, "by MintySoft" and the version at the bottom.
    Shown once each time the web app is opened, not again from page to page."""
    st = SPLASH["settings"]
    if st is None or not st["splash_on"]:
        return ""
    try:
        ms = int(max(1.0, min(10.0, float(st["splash_secs"]))) * 1000)
    except (TypeError, ValueError):
        ms = 3000
    return ('<div id=splash><img src=/static/logo.webp?v=%s width=720 height=240 style="height:auto;aspect-ratio:3/1" alt=""><img class=by src=/static/by-mintysoft.webp?v=%s width=480 height=91 alt="by MintySoft"><div>Version %s</div></div>'
            '<script>(function(){var s=document.getElementById("splash");try{if(sessionStorage.getItem("splash")){s.remove();return}'
            'sessionStorage.setItem("splash","1")}catch(e){}setTimeout(function(){s.remove()},%d)})()</script>') % (VERSION, VERSION, VERSION, ms)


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
<noscript><p>Open the <a href=/updates>Firmware update page</a> again in a minute.</p></noscript>
<script>(function(){var from="%(now)s",st=document.getElementById("ust"),bar=document.getElementById("ubar"),gone=false,stop=false;
function end(t,cls){stop=true;st.textContent=t;if(cls)st.className=cls;bar.value=100;setTimeout(function(){location="/updates"},4000)}
function tick(){if(stop)return;
fetch("/api/update",{cache:"no-store"}).then(function(r){if(r.status==401){location="/updates";stop=true;throw 0}return r.json()}).then(function(d){
if(d.version!=from)return end("Version "+d.version+" is installed and running.","ok");
if(gone&&!d.busy)return end("The board restarted and is still on version "+d.version+". The Firmware update page says why.","bad-t");
if(d.busy){bar.value=d.pct||0;st.textContent=d.step=="INSTALLING"?"Installing version %(v)s...":d.step=="RESTARTING"?"Restarting...":"Downloading version %(v)s: "+(d.pct||0)+"%%"}
else if(d.error){stop=true;st.textContent="The update did not install: "+d.error;st.className="bad-t";bar.value=0;
document.getElementById("uhint").innerHTML="Nothing has changed on the board. <a href=/updates>Back to Firmware update</a>"}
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


def live_picture():
    """Keeps the picture of the panel (id=pv) up to date. The board sends one only when it has changed, at one dot
    per light (the page draws the dots large), and is not asked again before it has answered."""
    return """<script>(function(){var i=document.getElementById("pv"),seen="",busy=false;
setInterval(function(){if(busy||document.hidden)return;busy=true;var c=new AbortController(),t=setTimeout(function(){c.abort()},5000);
fetch("/preview.png?scale=1&seen="+seen,{cache:"no-store",credentials:"same-origin",signal:c.signal}).then(function(r){if(r.status!=200)return;
return r.blob().then(function(b){var u=URL.createObjectURL(b);i.onload=i.onerror=function(){URL.revokeObjectURL(u)};i.src=u;seen=r.headers.get("X-Picture")||""})})
.catch(function(){}).then(function(){clearTimeout(t);busy=false})},700)})()</script>"""


def login_page(user, msg="", warn=True):
    body = ""
    if msg:
        body += '<div class="banner%s"><b>%s</b></div>' % (" warn" if warn else "", esc(msg))
    body += ("<form method=post action=/login class=card>"
             '<label>User name <input name=username value="%s" autocomplete=username readonly size=12></label><br>'
             "%s<br>%s<br><button class=big>Sign in</button></form>"
             "<p><small>Forgotten the board password? Put the card in a computer and add an empty file called <b>wifi-setup</b> to its "
             "boot partition. The board then opens the <b>TurboDMD-Colour-Setup</b> hotspot, where you set the Wi-Fi and a new "
             "board password. Nothing else is lost.</small></p>") % (
        esc(user), pw_field("password", "Board password", "current-password"), check("keep", True, "Keep me signed in on this device"))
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
    ph = "*****" if is_set else ""
    return pw_field(name, label, "new-password", size, ph) + (check(name + "__clear", False, "<small>clear</small>") if is_set else "")


def status_tag(e):
    if not e:
        return ""
    return ' <small class=%s>%s</small>' % ("ok" if e.startswith("ok") else "bad-t", esc(e))


def routes(app):
    s = app.settings
    SPLASH["settings"] = s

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

    def do_action(req):
        a = req.arg("a")
        back = req.arg("back", "/")
        if a == "message":
            app.bright.wake()
            app.send_text(req.arg("text"))
            app.log_message("web page")
        elif a == "mode":
            {"note": lambda: (app.engine.enter_note(), app.engine._arm_hold()), "dmd": app.engine.exit_note,
             "toggle": app.engine.toggle_note}.get(req.arg("m"), lambda: None)()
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
            if k in ("gif_on", "weather_screen_on"):
                s.update({k: req.arg("v") == "1"})
            return {"ok": True}
        elif a == "system":
            do = req.arg("do")
            if do == "pause":
                app.engine.set_paused(True)
            elif do == "resume":
                app.engine.set_paused(False)
            elif do in ("reboot", "shutdown"):
                app.log.add("%s from the web page" % do.capitalize())
                threading.Timer(1.5, system.reboot if do == "reboot" else system.shutdown).start()
                return page("Bye for now", "<p>%s. This page can be closed.</p>" % (
                    "Restarting: back in about a minute" if do == "reboot" else "Shutting down: wait 20 seconds before switching off"))
        return ("redirect", back)

    # ---------------- Board setup (Settings): brightness and the dark period ----------------
    def display(req):
        if req.method == "POST":
            return save_display(req)
        cur = int(s["brightness"])
        levels = [(v, "%d%%" % v) for v in sorted(set(LEVELS) | ({cur} if cur > 0 else set()))]
        if cur <= 0:
            levels.insert(0, (0, "Off"))
        times = lambda k: select(k, list(TIMES), fmt_hhmm(parse_hhmm(s[k]) % 1440) if parse_hhmm(s[k]) >= 0 else TIMES[0])
        # the ON/OFF button has a form of its own, so the choices belong to the form at the foot (form=bs)
        mine = lambda html_text: html_text.replace("<select ", "<select form=bs ", 1)
        body = """<a class=back href=/settings>&lsaquo; Settings</a><div class=title>Board setup</div><div class=dform>
<div class=drow><b>Display brightness</b>%s</div>
<div class=drow><b>Dark period</b><form method=post action=/display><input type=hidden name=k value=dark><button class="oo %s</button></form></div>
<div class=dnote id=dk0>Screen stays on all the time</div>
<div id=dk1><div class=dnote>Turn off the screen between these times</div><div class=dtimes>%s<span>and</span>%s</div></div>
</div><form method=post action=/display id=bs><div class=actbar><button class="send sv">Save</button></div></form>""" % (
            mine(select("brightness", levels, cur)), 'on">ON' if s["dark_on"] else 'off">OFF', mine(times("dark_from")), mine(times("dark_to")))
        return page("Board setup", body, "/settings", one=True, heading=False)

    def clock_font_name(f):
        """The name an owner sees: Run, Bold, the fonts that come with the board as on the Send a
        message page, a card's font by its file name. Nothing says which is which."""
        return {"run": "Run", "bold": "Bold"}.get(f) or FONT_NAMES.get(f) or os.path.basename(f.replace("builtin:", "")).rsplit(".", 1)[0]

    def save_display(req):
        """The Dark period button counts at once and comes by itself; Save sends the rest."""
        from .feeds_pages import already
        c = {}
        if req.form.get("k") == "dark" and not already(req, bool(s["dark_on"])):
            c["dark_on"] = not s["dark_on"]
        if "brightness" in req.form:
            c["brightness"] = form_int(req, "brightness", 0, 100, s["brightness"])
        for k in ("dark_from", "dark_to"):
            if req.form.get(k) in TIMES:
                c[k] = req.form[k]
        if c:
            s.update(c)
        return ("redirect", "/display")

    # ---------------- Files: see files_pages.py ----------------
    def config_txt(req):
        d = s.public()
        return ("raw", 200, json.dumps(d, indent=1, sort_keys=True), "text/plain; charset=utf-8", {})

    # ---------------- Wi-Fi: see wifi_pages.py; this is the setup hotspot's own page ----------------
    def setup(req):
        """The page the setup hotspot leads to: pick a network, type its Wi-Fi password."""
        msg = ""
        if req.method == "POST":
            ssid = req.arg("other").strip() or req.arg("ssid")
            pw = req.arg("password")
            admin = req.arg("admin")
            if not ssid:
                msg = "Pick a network first."
            elif admin and (len(admin) < 6 or admin != admin.strip()):
                msg = "NOT changed: the new board password needs at least 6 characters and no space at the start or the end."
            elif admin:
                s.update({"admin_password": admin})
                app.sessions.forget_all()
                app.log.add("Board password changed on the setup page")
            if ssid and not msg:
                threading.Thread(target=app.wifi.join, args=(ssid, pw, req.arg("country", "GB")), daemon=True).start()
                return page("Joining", "<p>Joining <b>%s</b>. The panel shows its new address in a moment. "
                                       "If it can't join, the hotspot opens again: try once more.</p>" % esc(ssid), bare=True)
        nets = "".join(opt(n, "%s (%d%%%s)" % (n, sig, "" if sec else ", open"), "") for n, sig, sec in app.wifi.networks)
        body = """%s<form method=post action=/setup class=card>
<label>Your home Wi-Fi network %s</label><br><label>or type its name <input name=other size=20></label><br>
%s<br>%s<br>%s <small>(at least 6 characters; user name %s)</small><br>
<button class=big>Join</button></form>""" % (
            "<div class=\"banner warn\"><b>%s</b></div>" % esc(msg) if msg else "",
            "<select name=ssid>%s</select>" % (nets or "<option value=''>(no networks found)</option>"),
            pw_field("password", "Wi-Fi password", "off", 20), text("country", "GB", "Country", 3),
            pw_field("admin", "New board password", "new-password", 16), esc(s["admin_user"]))
        return page("Wi-Fi setup", body, bare=True)

    # ---------------- Firmware update (called Updates before 2.9.0) ----------------
    # The page asks the board to look for a new version when it opens and every 30 seconds while
    # it stays open (/api/firmware). Revert is on the hidden /revert page (diag_pages.py).
    def updates(req):
        u = app.updater
        if req.method == "POST":
            if req.arg("a") == "install" and u.available():
                if s["skip_version"] == u.latest["version"]:
                    s.update({"skip_version": ""})
                u.install(u.latest)
                return install_page(u.latest["version"])
            return ("redirect", "/updates")
        body = """<div class=title>Firmware update</div><div class=urow>Firmware version <b>%s</b> installed</div>
<style>.wnew{color:var(--dim);font-size:14px;margin-top:-10px}.wnew+.ulist{margin:4px 0 16px;font-size:15px;line-height:1.5}#fw>.ucheck,#fw>.uok{margin-top:0}
@media(max-height:660px){.wnew{font-size:13px}.wnew+.ulist{margin:2px 0 6px;font-size:13px;line-height:1.3}#fw .ulist{font-size:13px;line-height:1.3;margin-top:5px;margin-bottom:0}#fw .uup{padding:6px 12px;font-size:15px}#fw .umore{font-size:13px;line-height:1.3;margin-top:0}}</style>
<div class=wnew>What's new</div><ul class=ulist>%s</ul>
<div id=fw><div class=ucheck>Checking for updates... please wait</div></div>
<form method=post action=/updates class=actbar id=fwb hidden><button class=send name=a value=install>Update now</button></form>
<script>(function(){var box=document.getElementById("fw"),btn=document.getElementById("fwb"),last="",wait=false;
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e}
function show(d){var k=JSON.stringify(d);if(k==last)return;last=k;box.textContent="";btn.hidden=!d.available;
if(d.available){var l=el("div","uup","Firmware version ");l.appendChild(el("b","",d.available));l.appendChild(document.createTextNode(" available - please update now"));box.appendChild(l);
if(d.lines.length){var u=el("ul","ulist");d.lines.forEach(function(t){u.appendChild(el("li","",t))});box.appendChild(u)}
if(d.more)box.appendChild(el("div","umore","and other changes"));
if(d.earlier)box.appendChild(el("div","umore","Also includes all earlier updates"))}
else if(d.error)box.appendChild(el("div","uok st-bad",d.error));
else box.appendChild(el("div","uok","Your board is running the latest firmware version"))}
function ask(){if(wait||document.hidden)return;wait=true;fetch("/api/firmware",{cache:"no-store"}).then(function(r){if(!r.ok)throw 0;return r.json()})
.then(function(d){wait=false;show(d)}).catch(function(){wait=false;if(!last)show({available:"",error:"Could not check for updates"});last=""})}
ask();setInterval(ask,30000)})()</script>""" % (VERSION, "".join("<li>%s</li>" % esc(t) for t in WHATS_NEW))
        return page("Firmware update", body, "/updates", one=True, heading=False)

    def api_firmware(req):
        """Looks for a new version now (once for several open pages) and says what there is."""
        from ..updates import summary_lines
        u = app.updater
        u.check_now()
        lines, more = summary_lines(u.latest.get("notes", "")) if u.available() else ([], False)
        return {"installed": VERSION, "available": u.latest["version"] if u.available() else "", "lines": lines, "more": more,
                "earlier": u.missed_earlier(),
                "error": "Could not check for updates" if u.error else ""}

    # ---------------- About (called Info before 2.8.0) ----------------
    def info(req):
        # The wording and the design are Paul's (2.16.0). Open-Meteo and Football-Data.org require their lines. The picture is the
        # one from the splash screen; the page hides its "by" (the first 74 of its 480 dots).
        body = ("<style>body{display:flex;flex-direction:column;min-height:100vh;min-height:100dvh}main{flex:1;width:100%;display:flex;flex-direction:column}.abt{text-align:center;font-size:14px;line-height:1.38}.abt p{margin:0 0 9px}.abt .n{font-size:20px;font-weight:800;margin:0}.abt .m{font-size:min(16px,4.6vw);white-space:nowrap}.abt .h{color:var(--dim);font-size:12px;font-weight:700;letter-spacing:.08em;margin:12px 0 3px}.abt .c{font-size:13.5px}.abt b{margin-right:4px}.abt .v{font-size:12px;color:var(--dim);margin:1px 0}.abt .q{margin:52px 0 0}.mint{display:block;width:30vw;max-width:150px;margin:auto auto 0;padding-top:8px}.mint span{display:block;overflow:hidden}.mint img{display:block;width:118%;height:auto;margin-left:-18%;mix-blend-mode:lighten}.ver{text-align:center;font-size:12px;line-height:1.2;color:var(--dim);margin:5px 0 2px}@media(max-height:600px){.abt{line-height:1.3}.abt p{margin-bottom:6px}.abt .h{margin-top:7px}.abt .q{margin-top:22px}}@media(max-width:340px){.abt,.abt .c{font-size:12.5px}.abt .v,.ver{font-size:11px}}"
                # 2.17.0: the logo is four fifths of the page wide, or as wide as the text below leaves room for (528px is what
                # the page needs without it, and it is 3 times as wide as high); the text is spread down the page
                ":root{--lw:calc((100dvh - 528px)*3)}@media(max-height:600px){:root{--lw:46vw}}"
                ".one header .brand img{width:min(80vw,var(--lw));max-width:560px}.abt{flex:1;display:flex;flex-direction:column}.abt p{margin:0}"
                ".abt .n,.abt .m+p,.abt .m+p+p,.abt .h,.abt .h+.c+.c,.abt .q{margin-top:auto}.abt .m+p,.abt .m+p+p,.abt .h,.abt .h+.c+.c{padding-top:7px}.abt .h{padding-bottom:3px}"
                ".abt .q{padding-top:16px;margin-bottom:auto}.mint{margin-top:0;padding-top:6px}</style>"
                "<div class=abt><p class=n>TurboDMD Colour</p><p class=v>Version @VER@</p><p class=m><a href=https://www.mintysoft.co.uk/turbodmd-colour>www.mintysoft.co.uk/turbodmd-colour</a></p>"
                "<p>Developed by Paul Rubens (Mfresh)<br>with a little help from Claude</p>"
                "<p>Open source software under the <a href=https://github.com/Mintysoft2026/turbodmd-colour/blob/main/LICENSE>GPL-3.0 licence</a></p>"
                "<p class=h>ACKNOWLEDGEMENTS</p><p class=c><b>Henner Zeller</b> rpi-rgb-led-matrix library<br><b>CodeMan38</b> Press Start 2P font<br><b>Jason Kottke</b> Silkscreen font<br><b>Peter Hull</b> VT323 font</p>"
                "<p class=c>Weather data from <a href=https://open-meteo.com/>Open-Meteo.com</a> (<a href=https://creativecommons.org/licenses/by/4.0/>licence</a>)<br>Football data provided by the Football-Data.org API</p>"
                "<p class=q>For all enquiries and support contact<br><a href=mailto:@MAIL@>@MAIL@</a></p></div>"
                "<a class=mint href=https://www.mintysoft.co.uk><span><img src='/static/by-mintysoft.webp?v=@VER@' width=480 height=91 alt=MintySoft></span></a><div class=ver>&copy; 2026 Paul Rubens (Mfresh). Names and logos are <a href=https://github.com/Mintysoft2026/turbodmd-colour/blob/main/BRANDING.md>protected</a>.</div>").replace("@MAIL@", SUPPORT_EMAIL).replace("@VER@", VERSION)
        return page("About", body, "/info", one=True)

    # ---------------- small JSON and picture endpoints ----------------
    def preview(req):
        """?seen=<X-Picture of the picture the page has>: 204 and no picture while it is still the same one."""
        sign = app.backend.last_sign()
        if req.query.get("seen") == sign:
            return ("raw", 204, "", "image/png", {"X-Picture": sign})
        return ("raw", 200, app.backend.last_png(int(req.query.get("scale", 6) or 6)), "image/png", {"X-Picture": sign})

    def api_state(req):
        return {"brightness": app.bright.current(), "display": app.engine.display_mode(), "showing": app.engine.showing(),
                "note_mode": app.engine.note_mode, "version": VERSION}

    from . import diag_pages, display_pages, feeds_pages, files_pages, home_pages, panel_pages, wifi_pages
    return {
        **feeds_pages.routes(app, page, esc),
        **display_pages.routes(app, page, esc, clock_font_name),
        **panel_pages.routes(app, page, esc),
        **home_pages.routes(app, page, esc, clock_font_name),
        **files_pages.routes(app, page, esc),
        **wifi_pages.routes(app, page, esc),
        **diag_pages.routes(app, page, esc),
        "/action": (do_action, False),
        "/display": (display, False),
        "/files/upload": (lambda req: ("raw", 405, "Send files with PUT from the Files page", "text/plain", {}), False), "/config.txt": (config_txt, False),
        "/setup": (setup, "setup"), "/updates": (updates, False),
        "/info": (info, False),
        "/preview.png": (preview, False), "/api/state": (api_state, False),
        "/api/firmware": (api_firmware, False), "/api/update": (lambda req: app.updater.progress_state(), False),
    }
