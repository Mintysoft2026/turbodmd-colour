"""The Display order (2.7.0): what the panel shows when nothing else owns it. Up to eight steps,
each one thing for a set time, round and round. Never the same thing twice running."""

KINDS = ("clock", "anim", "builtin", "minty", "ha")
NAMES = {"clock": "Clock", "anim": "Animations", "builtin": "Built-in feeds",
         "minty": "Mintyserver feeds", "ha": "Home Assistant feeds"}
SECONDS = (20, 30, 45, 60, 120, 180, 300)
DEFAULT_SECS = 45
MAX_STEPS = 8          # 6 before 2.9.0


def secs_name(v):
    return "%d seconds" % v if v < 60 else "1 minute" if v == 60 else "%d minutes" % (v // 60)


def clean(steps):
    """The list as it may be stored: known things, offered times, eight at most, and no step the
    same as the one before it (the last and the first count as neighbours too)."""
    out = []
    for st in steps if isinstance(steps, (list, tuple)) else []:
        try:
            kind, secs = st[0], int(float(st[1]))
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if kind not in KINDS or (out and out[-1][0] == kind):
            continue
        out.append([kind, min(SECONDS, key=lambda v: abs(v - secs))])
        if len(out) == MAX_STEPS:
            break
    while len(out) > 1 and out[-1][0] == out[0][0]:
        out.pop()
    return out or [["clock", DEFAULT_SECS]]


def offered(app):
    """(kind, name, usable) for the drop-downs: a feed source that is not in use is not listed,
    and Built-in feeds is listed greyed out while none is switched on."""
    s = app.settings
    out = [("clock", NAMES["clock"], True), ("anim", NAMES["anim"], True),
           ("builtin", NAMES["builtin"], builtin_used(app))]
    if s["feat_feed"]:
        out.append(("minty", NAMES["minty"], True))
    if s["use_ha"]:
        out.append(("ha", NAMES["ha"], True))
    return out


def starting(d):
    """The order a board starts with: Clock, Animations, then each feed in use, 45 seconds each."""
    steps = [["clock", DEFAULT_SECS], ["anim", DEFAULT_SECS]]
    if any(d.get(k) for k in ("feat_weather", "feat_news", "feat_countdown")):
        steps.append(["builtin", DEFAULT_SECS])
    if d.get("feat_feed"):
        steps.append(["minty", DEFAULT_SECS])
    if d.get("use_ha"):
        steps.append(["ha", DEFAULT_SECS])
    return steps


def has(steps, kind):
    return any(k == kind for k, _s in clean(steps))


def with_step(steps, kind):
    """The list with a step for these feeds in it, for when the first of them is switched on (2.11.0:
    built-in and Mintyserver feeds too, not just Home Assistant). A full list stays as it is."""
    steps = clean(steps)
    if has(steps, kind) or len(steps) >= MAX_STEPS:
        return steps
    return clean(steps + [[kind, DEFAULT_SECS]])


def builtin_used(app):
    """Is any built-in feed on that has a place in the order? Football has its own button instead."""
    return any(app.live.feature(p) for p in app.live.PAGES if p != "football")


def summary(steps):
    return " \u00b7 ".join(NAMES[k] for k, _s in clean(steps))
