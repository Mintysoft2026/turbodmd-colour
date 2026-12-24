"""Diagnostics (2.8.0: a menu of short pages, each one phone screen).

  /diag               the menu, and Sign out
  /settings/tests     the panel tests: pick one, see what it should look like, start it
  /diag/report        problems found, and the report to send, download or copy
  /diag/readout       every setting, with no passwords
  /settings/system    pause, restart, shut down
  /revert             linked from nowhere (the website's help gives the address): go back to the
                      previous version, or to the original software on a card that still has it
The panel's hardware settings (panel_pages.py) are reached from this menu too.
"""
import json
import threading

from .. import APP_NAME, diagnostics, system
from ..screens import PANEL_TESTS
from .feeds_pages import svg
from .pages import SIGN_OUT
from .panel_pages import summary as panel_summary

TESTS = [("colour", "Colour test", "", "")] + list(PANEL_TESTS) + [("logo", "Show logo", "", "")]


def routes(app, page, esc):
    s = app.settings

    def frame(title, back, inner):
        return page(title, '<a class=back href="%s">&lsaquo; %s</a><div class=title>%s</div>%s' % (back[0], back[1], esc(title), inner),
                    "/settings", one=True)

    def nav_row(icon, name, st, href, cls=""):
        return ('<a class=srow href="%s"><span class=ic>%s</span><span class=tx><b>%s</b><span class="%s">%s</span></span>'
                '<span class=go>&rsaquo;</span></a>') % (href, svg(icon), esc(name), cls, esc(st))

    DIAG = ("/diag", "Diagnostics")

    def menu(req):
        n = len(diagnostics.problems(app))
        rows = nav_row("grid", "Panel tests", "", "/settings/tests")
        rows += nav_row("doc", "Status report", "%d thing%s to look at" % (n, "" if n == 1 else "s") if n else "No problems found",
                        "/diag/report", "st-bad" if n else "")
        rows += nav_row("chip", "Display panel hardware", panel_summary(s), "/settings/panel")
        rows += nav_row("cog", "Settings readout", "", "/diag/readout")
        rows += nav_row("power", "Pause, restart or shut down", "Paused" if app.engine.paused else "", "/settings/system")
        return frame("Diagnostics", ("/settings", "Settings"), "<div class=stack>%s</div><div class=signout>%s</div>" % (rows, SIGN_OUT))

    # ---------------- panel tests ----------------
    def tests(req):
        if req.method == "POST":
            t = req.arg("t")
            if t == "stop":
                app.engine.stop_test()
                return ("redirect", "/settings/tests")
            if t in [k for k, _n, _e, _f in TESTS]:
                app.engine.run_test(t)
                return ("redirect", "/settings/tests?t=" + t)
            return ("redirect", "/settings/tests")
        cur = req.arg("t", "")
        opts = "".join('<option value="%s"%s data-ok="%s" data-bad="%s">%s</option>' % (
            k, " selected" if k == cur else "", esc(e), esc(f), esc(n)) for k, n, e, f in TESTS)
        body = ('<img id=pv class=hpv style="aspect-ratio:%d/%d" src="/preview.png" alt="What the panel shows">' % app.size +
                '<form method=post action=/settings/tests class=f><label><span>Test (30 seconds)</span><select name=t id=tt>%s</select></label>'
                '<p id=ok class=tnote></p><p id=bad class="dim tnote"></p><style>.tnote{font-size:14px;margin:6px 0}</style>'
                '<div class=actbar><button class=wide form=stopf>Stop the test</button><button class=send>Start</button></div></form>'
                '<form method=post action=/settings/tests id=stopf><input type=hidden name=t value=stop></form>'
                '<script>(function(){var t=document.getElementById("tt");function f(){var o=t.options[t.selectedIndex].dataset;'
                'document.getElementById("ok").textContent=o.ok?"You should see: "+o.ok:"";'
                'document.getElementById("bad").textContent=o.bad?"If not: "+o.bad:""}t.onchange=f;f();'
                'setInterval(function(){if(!document.hidden)document.getElementById("pv").src="/preview.png?"+Date.now()},700)})()</script>' % opts)
        return frame("Panel tests", DIAG, body)

    # ---------------- status report and settings readout ----------------
    COPY = '<button class=alt type=button onclick="rep.select();document.execCommand(\'copy\')">Copy</button>'

    def report(req):
        probs = diagnostics.problems(app)
        top = "<p class=ok><b>No problems found</b></p>" if not probs else \
            "<ul class='problems plist'>%s</ul>" % "".join("<li>%s</li>" % esc(p) for p in probs)
        mail = "mailto:%s?subject=" % diagnostics.SUPPORT_EMAIL
        body = """<div class=rpage>%s<textarea id=rep class=mono readonly>%s</textarea>
<div class=row><a class="btn alt" href=/diag.txt download=turbodmd-colour-report.txt>Download</a>%s</div></div>
<div class=actbar><button class=send type=button onclick=sendRep()>Send report by email</button></div>
<script>var rep=document.getElementById("rep");function sendRep(){var t=rep.value;if(t.length>1700){var i=t.indexOf('Recent events');var ev=i>0?t.substring(i):'';
t=(i>0?t.substring(0,i):t).substring(0,1100)+'\\n'+ev.substring(Math.max(0,ev.length-550))+'\\n(shortened: Download has the full text)'}
location.href='%s'+encodeURIComponent(%s)+'&body='+encodeURIComponent('Describe the problem:\\n\\n\\n\\n---- report ----\\n'+t)}</script>""" % (
            top, esc(diagnostics.report(app)), COPY, mail, json.dumps(diagnostics.email_subject()).replace("<", "\\u003c"))
        return frame("Status report", DIAG, body)

    def diag_txt(req):
        return ("raw", 200, diagnostics.report(app), "text/plain; charset=utf-8",
                {"Content-Disposition": "attachment; filename=turbodmd-colour-report.txt"})

    def readout(req):
        txt = json.dumps(s.public(), indent=1, sort_keys=True)
        return frame("Settings readout", DIAG, '<div class=rpage><textarea id=rep class=mono readonly>%s</textarea><div class=row>%s</div></div>'
                     '<script>var rep=document.getElementById("rep")</script>' % (esc(txt), COPY))

    # ---------------- pause, restart, shut down ----------------
    def system_page(req):
        paused = app.engine.paused
        body = ('<form method=post action=/action class=acts><input type=hidden name=a value=system>'
                '<input type=hidden name=back value=/settings/system>'
                '<button class=alt name=do value=%s>%s</button>'
                '<button class=alt name=do value=reboot onclick="return confirm(\'Restart the Raspberry Pi?\')">Restart</button>'
                '<button class=bad name=do value=shutdown onclick="return confirm(\'Shut down? Switch the power off and on to start it again.\')">Shut down</button>'
                '</form>') % ("resume" if paused else "pause", "Resume display" if paused else "Pause display")
        return frame("Pause, restart or shut down", DIAG, body)

    # ---------------- going back (hidden: linked from nowhere) ----------------
    def revert(req):
        u, there = app.updater, system.can_switch_old()
        if req.method == "POST" and req.form.get("a") == "rollback":
            prev = u.previous
            if u.can_switch_back() and u.switch_back():
                return page("Reverting", "<p>Going back to version %s and restarting...</p>" % esc(prev), refresh="20;url=/updates")
            return ("redirect", "/revert")
        if req.method == "POST" and req.form.get("a") == "original" and there:
            app.log.add("Switching to the original software from the web page")
            threading.Timer(1.5, system.switch_to_old).start()
            return page("Switching", "<p>Restarting into the original software. This page stops working. To come back:</p>" + way_back())
        card = "<form method=post action=/revert class='card rcard'><b>%s</b>%s</form>"
        if u.can_switch_back():
            body = card % ("Previous version", "<div class=dim>Settings go back to how they were before this version.</div>"
                           "<button class=bad name=a value=rollback onclick=\"return confirm('Revert to version %s?')\">Revert to version %s</button>" % (
                               esc(u.previous), esc(u.previous)))
        else:
            body = card % ("Previous version", "<div class=dim>%s</div>" % (
                "This version has only just been installed. Try again in a minute" if u.trial else "There is no previous version on this board"))
        if there:
            body += card % ("Original software", "<div class=dim>Write down the way back to %s first:</div>" % APP_NAME + way_back() +
                            "<button class=bad name=a value=original onclick=\"return confirm('Restart into the original software?')\">"
                            "Switch to the original software</button>")
        return page("Go back to earlier software", "<style>.one main{padding-bottom:78px}</style><div class=title>Go back to earlier software</div>" + body, "", one=True)

    def way_back():
        ip = esc(app.ip or "(the board's IP address)")
        return ("<ol class=steps><li>On a PC, open Command Prompt and type<br><code>ssh pi@%s</code></li>"
                "<li>If it says REMOTE HOST IDENTIFICATION HAS CHANGED, type<br><code>ssh-keygen -R %s</code><br>and do step 1 again</li>"
                "<li>Type the password of user pi</li>"
                "<li>Type<br><code>sudo bash /boot/*-switch.sh plus</code></li></ol>") % (ip, ip)

    return {"/diag": (menu, False), "/diag/report": (report, False), "/diag/readout": (readout, False), "/diag.txt": (diag_txt, False),
            "/settings/tests": (tests, False), "/settings/system": (system_page, False), "/revert": (revert, False),
            "/old-system": (lambda req: ("redirect", "/revert"), False)}      # its address in 2.8.0
