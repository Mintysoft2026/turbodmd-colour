"""Diagnostics (2.8.0: a menu of short pages, each one phone screen).

  /diag               the menu
  /settings/tests     the display tests: pick one, see what it should look like, start it
  /diag/system        what the board is made of, and the versions of what it runs
  /diag/report        problems found, and the report to send, download or copy
  /diag/export        Export all settings: every setting, no passwords or keys, to copy or send to support
  /settings/system    pause, restart, shut down
  /revert             linked from nowhere (the website's help gives the address): go back to the
                      previous version, or to the original software on a card that still has it
The panel's hardware settings (panel_pages.py) are reached from this menu too.
"""
import io
import json
import threading

from .. import APP_NAME, diagnostics, system
from ..screens import DISPLAY_TESTS, TEST_COLOURS, TestScreen, draw_test
from .feeds_pages import svg
from .pages import select
from .panel_pages import apply as panel_apply, numbers as panel_numbers, summary as panel_summary

TEST_STEP = TestScreen.length_ms // len(TEST_COLOURS)         # how long each colour of the Colours test shows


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
        n = len(diagnostics.problems(app, now=False))
        rows = nav_row("grid", "Display tests", "", "/settings/tests")
        rows += nav_row("doc", "Status report", "%d thing%s to look at" % (n, "" if n == 1 else "s") if n else "No problems found",
                        "/diag/report", "st-bad" if n else "")
        rows += nav_row("chip", "Display panel hardware", panel_summary(s), "/settings/panel")
        rows += nav_row("server", "System information", "", "/diag/system")
        rows += nav_row("cog", "Export all settings", "", "/diag/export")
        rows += nav_row("power", "Pause, restart or shut down", "Paused" if app.engine.paused else "", "/settings/system")
        return frame("Diagnostics", ("/settings", "Settings"), "<style>@media(max-height:620px){.stack .srow{min-height:50px;padding:3px 0}}</style><div class=stack>%s</div>" % rows)

    # ---------------- display tests (2.17.0: four tests, and the setting that cures a fault beside its test) ----------------
    PUSH = "To fix: switch off, then push the ribbon cables fully in at both ends. If that doesn't help, "

    def setting(test, name, key, values):
        """A hardware setting on the page of the test that shows its fault, with a Save of its own."""
        return ('<form method=post action=/settings/tests data-whole class=tset><input type=hidden name=a value=set><input type=hidden name=t value=%s>'
                '<div class=tline><label><span>%s</span>%s</label><button class="send sv">Save</button></div></form>'
                '<div class=tsm>Save restarts the display (about 15 seconds).</div>') % (test, name, select(key, values, s[key]))

    def fixes():
        return {
            "colours": "To fix: switch off, push the ribbon cables fully in at both ends, and check the power leads. "
                       "Dead pixels can only be fixed by replacing the panel.",
            "slanted": PUSH + "try a new ribbon cable.",
            "vertical": PUSH + "raise Signal slowdown by 1." + setting("vertical", "Signal slowdown", "gpio_slowdown", list(range(0, 6))),
            "shades": "To fix missing dim areas: set Colour depth to 11, or check the ribbon cables." +
                      setting("shades", "Colour depth", "pwm_bits", list(range(1, 12))) +
                      "<div class=tnx>To fix flickering: check the power leads and the power supply.</div>"}

    TEST_STYLE = ("<style>.tdet{margin:8px 0 0}.tfix{color:var(--dim);margin:10px 0 0}.tfix[hidden],.tdet[hidden]{display:none}.tset{margin:12px 0 0}"
                  ".tline{display:flex;gap:8px;align-items:flex-end}.tline label{flex:1;min-width:0;margin:0}.tline label span{display:block;font-size:13px}"
                  ".tline select{width:100%;height:44px;color:var(--text)}.tline button.send{flex:0 0 110px;width:auto;height:44px;min-height:44px;font-size:17px;border-radius:8px}"
                  ".tsm{font-size:14px;margin-top:8px}.tnx{margin-top:5px}#tt{width:100%;min-height:44px}"
                  "#pv{width:min(95vw,60dvh);margin-left:50%;margin-right:0;transform:translateX(-50%)}#go{background:#1f8a3b;color:#fff}#go.run{background:#b3261e}"
                  "@media(max-height:680px){.tdet{margin-top:6px}.tfix{margin-top:8px}.tset{margin-top:8px}}@media(max-height:640px){.one main{padding-top:2px}#pv{width:52vw;margin-top:1px;margin-bottom:5px}.tdet,.tfix{font-size:14px;line-height:1.3;margin-top:5px}.tset{margin-top:5px}"
                  ".tsm{font-size:13px;margin-top:4px}.tnx{margin-top:3px}.tline select,.tline button.send,#tt{height:40px;min-height:40px}}</style>")

    def tests(req):
        known = [k for k, _n, _d in DISPLAY_TESTS]
        t = req.arg("t", "")
        t = t if t in known else known[0]
        here = "/settings/tests?t=" + t
        if req.method == "POST":
            a = req.form.get("a")
            if a == "start":
                app.engine.run_test(t)
            elif a == "stop":
                app.engine.stop_test()
            elif a == "set" and panel_apply(app, panel_numbers(req.form, {"vertical": ("gpio_slowdown",), "shades": ("pwm_bits",)}.get(t, ()))):
                return page("Restarting", "<div class=title>Restarting</div><p>Restarting with the new setting(s)</p>", "/settings", refresh="15;url=" + here, one=True)
            return ("redirect", here)
        run, left = app.engine.test_running()
        fix = fixes()
        body = ('<img id=pv class=hpv style="aspect-ratio:%d/%d" src="/settings/tests/picture?t=%s" alt="What the panel should show">' % (app.size + (t,)) +
                '<div class=f><select name=t id=tt form=tf aria-label="Test">%s</select></div>' % "".join(
                    '<option value=%s%s>%s</option>' % (k, " selected" if k == t else "", esc(n)) for k, n, _d in DISPLAY_TESTS) +
                "".join('<div class=tdet data-t=%s%s>%s</div><div class=tfix data-t=%s%s>%s</div>' % (
                    k, h, esc(det), k, h, fix[k]) for k, _n, det in DISPLAY_TESTS for h in ["" if k == t else " hidden"]) +
                '<form method=post action=/settings/tests id=tf><div class=actbar><button class="send%s" id=go name=a value=%s>%s test</button></div></form>' % (
                    (" run", "stop", "Stop") if run else ("", "start", "Start")) + TEST_STYLE +
                """<script>(function(){var tt=document.getElementById("tt"),pv=document.getElementById("pv"),go=document.getElementById("go"),run="%s",end=Date.now()+%d,was="";
function show(){var k=tt.value,left=end-Date.now();if(run&&left<=0){run="";go.className="send";go.value="start";go.textContent="Start test"}
var u="/settings/tests/picture?t="+k+(run==k&&k=="colours"?"&ms="+Math.floor((%d-left)/%d)*%d:"");if(u!=was){if(was||run)pv.src=u;was=u}
[].forEach.call(document.querySelectorAll("[data-t]"),function(e){e.hidden=e.dataset.t!=k})}
tt.onchange=show;show();if(run)setInterval(show,250)})()</script>""" % (run, left, TestScreen.length_ms, TEST_STEP, TEST_STEP))
        return frame("Display tests", DIAG, body)

    def tests_picture(req):
        """What a test should look like: one dot of the picture for each light (the page draws them large)."""
        t = req.query.get("t", "")
        if t not in [k for k, _n, _d in DISPLAY_TESTS]:
            return ("raw", 404, "", "text/plain", {})
        try:
            ms = max(0, int(req.query.get("ms", 0)))
        except ValueError:
            ms = 0
        out = io.BytesIO()
        draw_test(t, app.size, int(s["panel_rows"]), ms).save(out, "PNG")
        return ("raw", 200, out.getvalue(), "image/png", {})

    # ---------------- system information (2.17.0) ----------------
    def sysinfo(req):
        rows = "".join("<div class=kv><span>%s</span><span>%s</span></div>" % (esc(k), esc(v)) for k, v in diagnostics.system_information(app))
        return frame("System information", DIAG, "<style>.sysi .kv{padding:clamp(1px,calc((100dvh - 540px)/24),9px) 0;line-height:1.35;font-size:14px}"
                     "@media(min-width:700px){.sysi .kv{padding:3px 0}}@media(max-height:620px){.sysi .kv{font-size:12.5px;line-height:1.25}}</style><div class=sysi>%s</div>" % rows)

    # ---------------- status report and export all settings ----------------
    # a wide screen has a taller logo: the box stops above the button at the foot
    WIDE = "<style>@media(min-width:600px){.rpage{height:calc(100dvh - 445px)}}</style>"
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
        return frame("Status report", DIAG, WIDE + body)

    def diag_txt(req):
        return ("raw", 200, diagnostics.report(app), "text/plain; charset=utf-8",
                {"Content-Disposition": "attachment; filename=turbodmd-colour-report.txt"})

    def export(req):
        """The box has every setting. The email, which can't be long, has the ones that were changed."""
        body = """<div class=rpage><p>Your Wi-Fi, board and broker passwords and your private keys are hidden. The email includes your Wi-Fi name and location.</p>
<textarea id=rep class=mono readonly aria-label="All settings">%s</textarea><div class=row>%s</div></div><textarea id=chg hidden readonly>%s</textarea>
<div class=actbar><button class=send type=button onclick=sendSet() style="font-size:min(17px,4.4vw)">Send to %s</button></div>
<script>var rep=document.getElementById("rep");function sendSet(){location.href='mailto:%s?subject='+encodeURIComponent(%s)+'&body='+encodeURIComponent('Describe the problem:\\n\\n\\n\\n---- settings ----\\n'+document.getElementById("chg").value)}</script>""" % (
            esc(diagnostics.export_settings(app)), COPY, esc(diagnostics.export_settings(app, email=True)), diagnostics.SUPPORT_EMAIL, diagnostics.SUPPORT_EMAIL,
            json.dumps(diagnostics.email_subject() + " settings").replace("<", "\\u003c"))
        return frame("Export all settings", DIAG, WIDE + body)

    # ---------------- pause, restart, shut down ----------------
    def system_page(req):
        paused = app.engine.paused
        body = ('<form method=post action=/action class=acts data-whole><input type=hidden name=a value=system>'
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
                "<li>Type the Raspberry Pi password (user pi)</li>"
                "<li>Type<br><code>sudo bash /boot/*-switch.sh plus</code></li></ol>") % (ip, ip)

    return {"/diag": (menu, False), "/diag/report": (report, False), "/diag/export": (export, False), "/diag/readout": (lambda req: ("redirect", "/diag/export"), False), "/diag.txt": (diag_txt, False),
            "/settings/tests": (tests, False), "/settings/tests/picture": (tests_picture, False), "/diag/system": (sysinfo, False), "/settings/system": (system_page, False), "/revert": (revert, False),
            "/old-system": (lambda req: ("redirect", "/revert"), False)}      # its address in 2.8.0
