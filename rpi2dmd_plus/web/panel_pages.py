"""Display panel hardware (2.7.0): what LED panels are wired to the board. Set once when the
board is built, so it lives under Settings, Diagnostics. Two pages, each
one phone screen: the size and wiring, and the finer timing settings. Saving a change restarts
the app, because the panel driver takes these only when it starts."""
from ..backend import PICTURES
from .pages import check, select, text

MULTIPLEX = ["0 direct", "1 Stripe", "2 Checkered", "3 Spiral", "4 ZStripe", "5 ZnMirrorZStripe", "6 Coreman", "7 Kaler2Scan",
             "8 ZStripeUneven", "9 P10-128x4-Z", "10 QiangLiQ8", "11 InversedZStripe", "12 P10Outdoor1R1G1-1",
             "13 P10Outdoor1R1G1-2", "14 P10Outdoor1R1G1-3", "15 P10CoremanMapper", "16 P8Outdoor1R1G1", "17 FlippedStripe",
             "18 P10Outdoor32x16HalfScan", "19 P10Outdoor32x16QuarterScan", "20 P3Outdoor64x64MultiplexMapper",
             "21 DoubleZMultiplex", "22 P4Outdoor80x40Mapper"]
WIRING = ["regular", "adafruit-hat", "adafruit-hat-pwm", "regular-pi1", "classic", "classic-pi1", "compute-module"]
INTS = (("panel_cols", 8, 256), ("panel_rows", 8, 64), ("panel_chain", 1, 12), ("panel_parallel", 1, 3),
        ("gpio_slowdown", 0, 5), ("pwm_bits", 1, 11), ("pwm_lsb_ns", 50, 3000), ("multiplexing", 0, 22),
        ("row_addr_type", 0, 5), ("scan_mode", 0, 1), ("limit_refresh_hz", 0, 1000), ("fps", 5, 60))
LIVE = ("panel_swap", "panel_picture")          # these count at once, with no restart
WORDS = ("rgb_order", "hardware_mapping", "pixel_mapper", "panel_type", "led_extra_options")
TICKS = ("disable_hw_pulsing", "inverse_colors")


def summary(s):
    n = int(s["panel_chain"]) * int(s["panel_parallel"])
    return "%d x %d \u00b7 %d panel%s" % (int(s["panel_cols"]) * int(s["panel_chain"]), int(s["panel_rows"]) * int(s["panel_parallel"]),
                                         n, "" if n == 1 else "s")


def numbers(form, keys=None):
    """The number settings in a form that was sent, each kept within its limits."""
    c = {}
    for k, lo, hi in INTS:
        if k in form and (keys is None or k in keys):
            try:
                c[k] = max(lo, min(hi, int(float(form[k]))))
            except (ValueError, OverflowError):
                pass
    return c


def apply(app, c):
    """Store hardware settings. True if the app is restarting to use them."""
    s = app.settings
    changed = [k for k, v in c.items() if str(v) != str(s[k])]
    s.update(c)
    changed = [k for k in changed if k not in LIVE]
    if not changed or app.simulate:
        return False
    app.log.add("Display panel hardware changed (%s): restarting" % ", ".join(changed))
    app.updater.restart()
    return True


def routes(app, page, esc):
    s = app.settings

    def lab(name, field):
        return "<label><span>%s</span>%s</label>" % (name, field)

    def box(k, typ="text", extra=""):
        return '<input type=%s name="%s" value="%s" %s>' % (typ, k, esc(s[k]), extra)

    def save(req, back, ticks=()):
        f, c = req.form, numbers(req.form)
        for k in WORDS:
            if k in f:
                c[k] = f[k].strip()
        for k in ticks:
            c[k] = f.get(k) == "1"
        if "panel_swap" in f:
            c["panel_swap"] = f["panel_swap"] == "1"
        if f.get("panel_picture") in PICTURES:
            c["panel_picture"] = f["panel_picture"]
        if apply(app, c):
            return page("Restarting", "<p>The panel settings changed, so the app is restarting. This page goes back in 15 seconds.</p>",
                        refresh="15;url=%s" % back)
        return ("redirect", back)

    def panel(req):
        if req.method == "POST":
            return save(req, "/settings/panel")
        body = ("""<a class=back href=/diag>&lsaquo; Diagnostics</a><div class=title>Display panel hardware</div>
<form method=post action=/settings/panel class="f cform">
<style>.cform .two label{margin:4px 0}.cform .dnote{margin:2px 0 4px}@media(max-height:650px){.cform .two label{margin:1px 0}.cform .two label span{line-height:1.2}.cform select{min-height:34px;padding-top:3px;padding-bottom:3px}.cform .srow{min-height:36px;padding:2px 0}.cform .dnote{font-size:13px;margin:0 0 2px}}</style><div class=dnote>Only change these if you have fitted different panels.</div>
<div class=two>%s%s</div><div class=two>%s%s</div><div class=two>%s%s</div><div class=two>%s%s</div>
<a class=srow href=/settings/panel/more><span class=tx><b>More panel settings</b></span><span class=go>&rsaquo;</span></a>
<div class=actbar><button class="send sv">Save</button></div></form>""") % (
            lab("Panel width", select("panel_cols", [16, 32, 40, 64, 80, 128], s["panel_cols"])),
            lab("Panel height", select("panel_rows", [8, 16, 32, 64], s["panel_rows"])),
            lab("Panels across", select("panel_chain", list(range(1, 13)), s["panel_chain"])),
            lab("Panels down", select("panel_parallel", [1, 2, 3], s["panel_parallel"])),
            lab("Colour order", select("rgb_order", ["RGB", "RBG", "BRG", "BGR", "GRB", "GBR"], s["rgb_order"])),
            lab("Wiring", select("hardware_mapping", WIRING, s["hardware_mapping"])),
            lab("Left and right panels", select("panel_swap", [("0", "Normal"), ("1", "Swapped over")], "1" if s["panel_swap"] else "0")),
            lab("Picture", select("panel_picture", list(zip(PICTURES, ("Normal", "Upside down", "Left panel upside down", "Right panel upside down"))),
                                  s["panel_picture"])))
        return page("Display panel hardware", body, "/settings", one=True)

    def more(req):
        if req.method == "POST":
            return save(req, "/settings/panel/more", TICKS)
        body = ("""<a class=back href=/settings/panel>&lsaquo; Display panel hardware</a><div class=title>More panel settings</div>
<form method=post action=/settings/panel/more class="f cform pform">
<div class=two>%s%s</div><div class=two>%s%s</div><div class=two>%s%s</div><div class=two>%s%s</div>
<div class=two>%s%s</div><div class=two>%s<div class=ptick>%s%s</div></div>
<div class=actbar><button class="send sv">Save</button></div></form>""") % (
            lab("Signal slowdown", select("gpio_slowdown", list(range(0, 6)), s["gpio_slowdown"])),
            lab("Frames a second", box("fps", "number", "min=5 max=60")),
            lab("Colour depth (bits)", select("pwm_bits", list(range(1, 12)), s["pwm_bits"])),
            lab("Shortest pulse (ns)", box("pwm_lsb_ns", "number", "min=50 max=3000")),
            lab("Multiplexing", select("multiplexing", list(enumerate(MULTIPLEX)), s["multiplexing"])),
            lab("Row addressing", select("row_addr_type", list(range(0, 6)), s["row_addr_type"])),
            lab("Scan", select("scan_mode", [(0, "Progressive"), (1, "Interlaced")], s["scan_mode"])),
            lab("Refresh limit (Hz)", box("limit_refresh_hz", "number", "min=0 max=1000")),
            lab("Pixel mapper", box("pixel_mapper")), lab("Panel type", box("panel_type")),
            lab("Extra options", box("led_extra_options")),
            check("disable_hw_pulsing", s["disable_hw_pulsing"], "No hardware pulsing"),
            check("inverse_colors", s["inverse_colors"], "Inverse colours"))
        return page("More panel settings", body, "/settings", one=True)

    return {"/settings/panel": (panel, False), "/settings/panel/more": (more, False)}
