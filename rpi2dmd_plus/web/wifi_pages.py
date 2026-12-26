"""Wi-Fi settings (2.8.0: a menu of short pages, each one phone screen).

  /wifi            the menu
  /wifi/network    what the board is joined to, and the setup hotspot
  /wifi/password   the admin password
  /wifi/name       the name on the network
  /wifi/timezone   the time zone
"""
import threading

from .. import STARTING_PASSWORDS, system
from .feeds_pages import svg
from .pages import pw_field, select, text


def routes(app, page, esc):
    s = app.settings

    def frame(title, inner, msg=""):
        m = '<div class="banner%s"><b>%s</b></div>' % (" warn" if msg.startswith("NOT") else "", esc(msg)) if msg else ""
        return page(title, "<a class=back href=/wifi>&lsaquo; Wi-Fi settings</a><div class=title>%s</div>%s%s" % (esc(title), m, inner),
                    "/settings", one=True)

    def nav_row(icon, name, st, href, cls=""):
        return ('<a class=srow href="%s"><span class=ic>%s</span><span class=tx><b>%s</b><span class="%s">%s</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (href, svg(icon), esc(name), cls, esc(st))

    def form(action, fields, button="Save"):
        return ('<form method=post action=/wifi/%s class="wform">%s'
                '<div class=actbar><button class=send>%s</button></div></form>') % (action, fields, button)

    def menu(req):
        ssid, _dbm = system.wifi_signal()
        ok = bool(ssid) or app.network_ok()
        starting = s["admin_password"] in STARTING_PASSWORDS
        rows = nav_row("link", "Network", ssid or ("Connected" if ok else "Not connected"), "/wifi/network", "" if ok else "st-bad")
        rows += nav_row("lock", "Admin password", "Still the starting password" if starting else "Set", "/wifi/password",
                        "st-bad" if starting else "")
        rows += nav_row("server", "Name on the network", "%s.local" % s["hostname"], "/wifi/name")
        rows += nav_row("clock", "Time zone", s["timezone"], "/wifi/timezone")
        return page("Wi-Fi settings", "<a class=back href=/settings>&lsaquo; Settings</a><div class=title>Wi-Fi settings</div>"
                    "<div class=stack>%s</div>" % rows, "/settings", one=True)

    def network(req):
        if req.method == "POST":
            threading.Thread(target=app.wifi.open_hotspot, args=(True,), daemon=True).start()
            return page("Wi-Fi setup", "<p>The setup hotspot <b>TurboDMD-Colour-Setup</b> is opening. This page will stop working: join "
                                       "that network on your phone and the setup page opens.</p>")
        ssid, dbm = system.wifi_signal()
        kv = lambda k, v: "<div class=kv><span>%s</span><span>%s</span></div>" % (k, v)
        rows = kv("Wi-Fi", esc(ssid) if ssid else "Connected" if app.network_ok() else "<span class=bad-t>Not connected</span>")
        if dbm is not None:
            rows += kv("Signal", "%d dBm" % dbm)
        rows += kv("IP address", esc(app.ip or "-")) + kv("Name", "%s.local" % esc(s["hostname"]))
        body = rows + ("<div class=note>To join a different Wi-Fi, open the setup hotspot"
                       "<details class=inf><summary aria-label='More information'>i</summary><div>It also opens by itself if the Wi-Fi is missing for "
                       "3 minutes, or when a file called <b>wifi-setup</b> is put on the card's boot partition. Or put a file "
                       "<b>turbodmd-wifi.txt</b> there with lines ssid=..., password=..., country=GB.</div></details></div>"
                       "<form method=post action=/wifi/network><div class=actbar><button class=send onclick=\"return confirm('Open the setup hotspot? "
                       "This page will stop working until the Wi-Fi is set again.')\">Open the setup hotspot</button></div></form>")
        return frame("Network", body)

    def password(req):
        msg = ""
        if req.method == "POST":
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
        body = form("password", "<p>User name: <b>%s</b></p>%s%s<div class=note>At least 6 characters. Changing it signs out every device.</div>" % (
            esc(s["admin_user"]), pw_field("p1", "New password", "new-password", 14, "*****"), pw_field("p2", "Again", "new-password", 14, "*****")), "Change")
        return frame("Admin password", body, msg)

    def name(req):
        if req.method == "POST":
            new = system.set_hostname(req.arg("hostname")) if not app.simulate else req.arg("hostname")
            s.update({"hostname": new})
            return ("redirect", "/wifi")
        return frame("Name on the network", form("name", "<p>%s <b>.local</b></p>" % text("hostname", s["hostname"], "", 16)))

    def timezone(req):
        if req.method == "POST":
            s.update({"timezone": req.arg("timezone")})
            return ("redirect", "/wifi")
        return frame("Time zone", form("timezone", "<p>%s</p>" % select("timezone", system.timezones(), s["timezone"])))

    return {"/wifi": (menu, False), "/wifi/network": (network, False), "/wifi/password": (password, False),
            "/wifi/name": (name, False), "/wifi/timezone": (timezone, False)}
