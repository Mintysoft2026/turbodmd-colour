import base64
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from rpi2dmd_plus import VERSION

from rpi2dmd_plus.app import App
from rpi2dmd_plus.web.server import WebServer

PAGES = ["/", "/display", "/feeds", "/feeds/builtin", "/feeds/group?g=sport", "/feeds/set?f=weather", "/feeds/schedule", "/feeds/setup", "/feeds/connection", "/mintyserver", "/files", "/files/add", "/files/folders", "/files/fonts", "/wifi", "/updates", "/diag", "/info",
         "/config.txt", "/api/state", "/diag.txt", "/preview.png"]


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    d = tmp_path_factory.mktemp("state")
    app = App(str(d), str(d / "media"), simulate=True)
    app.settings.update({"openweather_key": "SECRET-API-KEY-1", "trains_key": "SECRET-TRAINS"})
    s = socket.socket(); s.bind(("", 0)); port = s.getsockname()[1]; s.close()
    WebServer(app, port).start()
    time.sleep(0.2)
    return app, "http://127.0.0.1:%d" % port


def get(url, auth=True, data=None, method=None):
    req = urllib.request.Request(url, data=data, method=method)
    if auth:
        req.add_header("Authorization", "Basic " + base64.b64encode(b"admin:rpi2dmd").decode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_pages_need_password(web):
    _, base = web
    for p in PAGES:
        assert get(base + p, auth=False)[0] == 401, p


def test_pages_load_without_secrets(web):
    _, base = web
    for p in PAGES:
        code, body = get(base + p)
        assert code == 200, p
        assert b"SECRET-API-KEY-1" not in body and b"SECRET-TRAINS" not in body, p


def test_scoreboard_removed(web):
    app, base = web
    assert get(base + "/score")[0] == 404
    code, body = get(base + "/")
    assert b"Scoreboard" not in body and b"Show logo" in get(base + "/settings/tests")[1]
    assert not app.settings["feat_scoreboard"]


def test_files_folder_switches(web):
    import os
    from PIL import Image
    app, base = web
    for f in ("Halloween", "Pinball"):
        os.makedirs(os.path.join(app.media_dir, "gif", f), exist_ok=True)
        Image.new("RGB", (8, 8)).save(os.path.join(app.media_dir, "gif", f, "A.gif"))
    app.library.scan()
    code, _ = get(base + "/files/folders", data=b"a=save&shown=Halloween&shown=Pinball&on=Pinball", method="POST")
    assert code in (200, 302, 303)
    assert app.settings["gif_off"] == ["Halloween"]
    code, body = get(base + "/files/folders")
    assert b'value="Pinball" checked' in body and b'value="Halloween">' in body


def test_send_message(web):
    app, base = web
    data = urllib.parse.urlencode({"a": "message", "text": "HELLO|THERE"}).encode()
    get(base + "/action", data=data)
    assert app.engine.note_mode and app.engine.board[0][5] == 8


def test_save_display_keeps_secret(web):
    app, base = web
    data = urllib.parse.urlencode({"brightness": "55", "openweather_key": "", "hold_min": "5"}).encode()
    get(base + "/display", data=data)
    assert app.settings["brightness"] == 55 and app.settings["hold_min"] == 10      # 2.6.0: message choices are not on this page
    assert app.settings["openweather_key"] == "SECRET-API-KEY-1"


def test_upload(web):
    app, base = web
    from PIL import Image
    import io
    b = io.BytesIO(); Image.new("RGB", (128, 32), (255, 0, 0)).save(b, "GIF")
    code, _ = get(base + "/files/upload?dir=gif/Test&name=RED.gif", data=b.getvalue(), method="PUT")
    assert code == 200 and app.library.find("RED")
    code, _ = get(base + "/files/upload?dir=../../etc&name=x.gif", data=b"x", method="PUT")
    assert code == 400


def post(base, path, **form):
    return get(base + path, data=urllib.parse.urlencode(form).encode())


def test_feeds_menu_rows_follow_the_setup(web):
    app, base = web
    app.settings.update({"feat_feed": False, "use_ha": False, "feat_mqtt": False})
    body = get(base + "/feeds")[1].decode()
    assert "TurboDMD Colour built-in feeds" in body and "Feed display schedule" in body
    assert "Mintyserver" not in body and "Home Assistant feeds" not in body and ">Home Assistant<" in body and "Not used" in body
    assert "class=one" in body and "ive info" not in body
    app.settings.update({"feat_feed": True})
    body = get(base + "/feeds")[1].decode()
    assert "Mintyserver feeds" in body and "Mintyserver connection" in body and "Home Assistant feeds" not in body
    app.settings.update({"feat_feed": False, "use_ha": True})
    body = get(base + "/feeds")[1].decode()
    assert "Home Assistant feeds" in body and "Home Assistant setup" in body and "Mintyserver" not in body
    assert get(base + "/features")[0] == 200                     # the old address still lands on Feeds
    app.settings.update({"use_ha": False})


def test_builtin_feed_buttons(web):
    app, base = web
    app.settings.update({"feat_weather": False, "feat_football": False, "football_key": "", "countdown_date": ""})
    body = get(base + "/feeds/builtin")[1].decode()
    assert body.count('class="oo off"') >= 1 and "Sport" in body and "Travel" in body and "/feeds/set?f=weather" in body
    assert 'class="oo na" disabled' in body and "Needs a date" in body              # countdown has no date
    post(base, "/feeds/toggle", k="b:weather", back="/feeds/builtin")
    assert app.settings["feat_weather"] is True
    assert 'class="oo on"' in get(base + "/feeds/builtin")[1].decode()
    post(base, "/feeds/toggle", k="b:weather", back="/feeds/builtin")
    assert app.settings["feat_weather"] is False
    # a feed that needs a key cannot be switched on, whatever is posted
    body = get(base + "/feeds/group?g=sport")[1].decode()
    assert "Enter key to enable" in body and 'class="oo na" disabled' in body
    post(base, "/feeds/toggle", k="b:football", back="/feeds/group?g=sport")
    assert app.settings["feat_football"] is False
    post(base, "/feeds/set?f=football", football_key="KEY-ABC", football_team="57")
    assert app.settings["football_key"] == "KEY-ABC"
    body = get(base + "/feeds/group?g=sport")[1].decode()
    assert 'class="oo off"' in body and "KEY-ABC" not in body
    assert "KEY-ABC" not in get(base + "/feeds/set?f=football")[1].decode()
    post(base, "/feeds/toggle", k="b:football", back="/feeds/group?g=sport")
    assert app.settings["feat_football"] is True
    post(base, "/feeds/set?f=football", football_key__clear="1", football_team="57")     # key removed: off again
    assert app.settings["feat_football"] is False and app.settings["football_key"] == ""
    # the toggle never sends the browser anywhere else
    req = urllib.request.Request(base + "/feeds/toggle", data=b"k=x&back=//evil.example/")
    req.add_header("Authorization", "Basic " + base64.b64encode(b"admin:rpi2dmd").decode())

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        urllib.request.build_opener(NoRedirect).open(req)
        loc = ""
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location", "")
    assert loc == "/feeds"


def test_feed_settings_pages_save_and_go_back(web):
    app, base = web
    body = get(base + "/feeds/set?f=weather")[1].decode()
    assert "savebar" in body and "Built-in feeds" in body and "details class=inf" in body
    post(base, "/feeds/set?f=weather", weather_place="henley", weather_lat="51.53", weather_lon="-0.90", weather_postcode="")
    assert app.settings["weather_place"] == "HENLEY" and app.settings["weather_lat"] == "51.53"
    post(base, "/feeds/set?f=countdown", countdown_name="holiday", countdown_date="2099-01-01")
    assert app.settings["countdown_name"] == "HOLIDAY"
    assert 'class="oo off"' in get(base + "/feeds/builtin")[1].decode()


def test_schedule_page_takes_whole_and_part_seconds(web):
    app, base = web
    app.settings.update({"info_secs": 3.5})
    body = get(base + "/feeds/schedule")[1].decode()
    assert "Feed display schedule" in body and "step=any" in body and 'value="3.5"' in body and "min=3 max=600" in body
    post(base, "/feeds/schedule", info_every_min="4", info_secs="20")
    assert app.settings["info_secs"] == 20 and app.settings["info_every_min"] == 4
    post(base, "/feeds/schedule", info_every_min="4", info_secs="1000")
    assert app.settings["info_secs"] == 600
    assert "step=any" in get(base + "/display")[1].decode()


def test_readings_by_group_and_single(web):
    import json
    app, base = web
    app.settings.update({"feat_feed": True, "feed_groups_off": [], "feed_items_off": []})
    for i, (item, label) in enumerate((("lexus.range", "RANGE"), ("lexus.odometer", "ODOMETER"), ("powerwall.battery", "POWERWALL"))):
        app.feed.update(item, json.dumps({"label": label, "text": "%d MI" % i, "order": i}).encode())
    app.feed.update("kitchen.temp", json.dumps({"label": "KITCHEN", "text": "21"}).encode(), "h")
    body = get(base + "/feeds/source?src=m")[1].decode()
    assert "Lexus" in body and "Powerwall" in body and "2 of 2 readings shown" in body and "Kitchen" not in body
    assert len(app.feed.shown()) == 3                              # Home Assistant is off, so its reading is not shown
    post(base, "/feeds/toggle", k="i:m:lexus.odometer", back="/feeds/readings?src=m&g=lexus")
    assert [p["id"] for p in app.feed.shown()] == ["lexus.range", "powerwall.battery"]
    assert "1 of 2 readings shown" in get(base + "/feeds/source?src=m")[1].decode()
    body = get(base + "/feeds/readings?src=m&g=lexus")[1].decode()
    assert "Odometer" in body and "1 MI" in body and body.count('class="oo off"') == 1
    post(base, "/feeds/toggle", k="g:m:lexus", back="/feeds/source?src=m")
    assert [p["id"] for p in app.feed.shown()] == ["powerwall.battery"]
    post(base, "/feeds/toggle", k="g:m:lexus", back="/feeds/source?src=m")
    post(base, "/feeds/toggle", k="i:m:lexus.odometer", back="/feeds")
    assert len(app.feed.shown()) == 3
    app.settings.update({"use_ha": True})
    assert len(app.feed.shown()) == 4 and "Kitchen" in get(base + "/feeds/source?src=h")[1].decode()
    app.settings.update({"use_ha": False, "feat_feed": False})
    assert app.feed.shown() == [] and not app.info_available("feed")
    app.feed.clear()


def test_long_lists_are_split_over_pages(web):
    import json
    app, base = web
    app.settings.update({"feat_feed": True})
    for i in range(20):
        app.feed.update("house.r%02d" % i, json.dumps({"label": "R%02d" % i, "text": "x", "order": i}).encode())
    body = get(base + "/feeds/readings?src=m&g=house")[1].decode()
    assert body.count("class=\"srow\"") + body.count("class=srow") <= 7 and "Page 1 of 4" in body and "R06" not in body
    assert "R06" in get(base + "/feeds/readings?src=m&g=house&p=1")[1].decode()
    app.feed.clear()
    app.settings.update({"feat_feed": False})


def test_connection_and_private_mintyserver_page(web):
    app, base = web
    app.settings.update({"feat_feed": False, "use_ha": False, "feat_mqtt": False, "mqtt_password": "SECRET-PW"})
    body = get(base + "/feeds/connection")[1].decode()
    assert "Do you want to use your TurboDMD Colour with Home Assistant?" in body and "mqtt_host" not in body
    assert "/mintyserver" not in get(base + "/feeds")[1].decode() and "/mintyserver" not in get(base + "/")[1].decode()
    body = get(base + "/mintyserver")[1].decode()
    assert ("Caution - Do not activate MintyServer! Doing so could cause irreparable damage to your screen. "
            "Don't say you weren't warned!!") in body.replace("&#x27;", "'")
    post(base, "/feeds/toggle", k="mintyserver", back="/mintyserver")
    assert app.settings["feat_feed"] is True
    post(base, "/mintyserver", feed_prefix=" home/pieces/ ")
    assert app.settings["feed_prefix"] == "home/pieces"
    post(base, "/mintyserver", feed_prefix="bad/#")
    assert app.settings["feed_prefix"] == "mintyserver/feed/turbodmd_colour"
    body = get(base + "/feeds/connection")[1].decode()
    assert "Mintyserver connection" in body and "mqtt_host" in body and "SECRET-PW" not in body and "pill bad" in body
    post(base, "/feeds/connection", mqtt_host="192.0.2.9", mqtt_port="1883", mqtt_user="u")
    assert app.settings["feat_mqtt"] is True and app.settings["mqtt_password"] == "SECRET-PW"
    post(base, "/feeds/toggle", k="ha", back="/feeds/connection")
    assert app.settings["use_ha"] is True and "Home Assistant setup" in get(base + "/feeds/connection")[1].decode()
    app.settings.update({"feat_feed": False, "use_ha": False, "feat_mqtt": False})
    assert b"Data feed: off" in get(base + "/diag.txt")[1]


def test_timers_are_gone(web):
    app, base = web
    body = get(base + "/")[1].decode()
    assert "Timer<" not in body and ">Timer" not in body and "ive info" not in body
    app.command("timer", "5")
    assert not app.timers.running()


def test_home_screen_icons_and_manifest(web):
    import json
    from PIL import Image
    import io
    _, base = web
    code, body = get(base + "/manifest.webmanifest", auth=False)       # Android fetches it without signing in
    m = json.loads(body)
    assert code == 200 and m["name"] == "TurboDMD Colour" and m["display"] == "standalone"
    for icon in m["icons"]:
        code, png = get(base + icon["src"], auth=False)
        assert code == 200 and "%dx%d" % Image.open(io.BytesIO(png)).size == icon["sizes"]
    code, png = get(base + "/apple-touch-icon.png", auth=False)
    assert code == 200 and Image.open(io.BytesIO(png)).size == (180, 180)
    assert b"rel=manifest" in get(base + "/")[1] and b"rel=manifest" in get(base + "/login", auth=False)[1]


def test_install_progress(web):
    import json
    app, base = web
    assert get(base + "/api/update", auth=False)[0] == 401
    d = json.loads(get(base + "/api/update")[1])
    assert d == {"version": VERSION, "busy": False, "pct": None, "step": "", "error": ""}
    u = app.updater
    u.busy = True
    try:
        u._progress(42)
        d = json.loads(get(base + "/api/update")[1])
        assert d["busy"] and d["pct"] == 42 and d["step"] == "UPDATING..."
        u._progress(100, "INSTALLING")
        assert json.loads(get(base + "/api/update")[1])["step"] == "INSTALLING"
    finally:
        u.busy = False
        app.engine.set_progress(None)
    from rpi2dmd_plus.web import pages
    html = pages.install_page("2.5.1")
    assert "<progress" in html and "/api/update" in html and "2.5.1" in html and 'from="%s"' % VERSION in html


def test_feeds_setup_page(web):
    app, base = web
    app.settings.update({"always_clock": True, "corner_clock_size": "regular", "info_colours": "follow"})
    body = get(base + "/feeds")[1].decode()
    assert "Feeds setup" in body and "Regular clock always shown" in body
    body = get(base + "/feeds/setup")[1].decode()
    assert "Always show clock" in body and "Clock size" in body and "Colour of the feeds" in body and 'class="oo on"' in body
    post(base, "/feeds/setup", clock_size="large", info_colours="mixed")
    assert app.settings["corner_clock_size"] == "large" and app.settings["clock_size"] == 16 and app.settings["info_colours"] == "mixed"
    post(base, "/feeds/setup", clock_size="huge", info_colours="pink")
    assert app.settings["corner_clock_size"] == "large" and app.settings["clock_size"] == 16 and app.settings["info_colours"] == "mixed"
    post(base, "/feeds/toggle", k="clock", back="/feeds/setup")
    assert app.settings["always_clock"] is False and "Clock not shown" in get(base + "/feeds")[1].decode()
    assert "/feeds/setup" not in get(base + "/display")[1].decode()      # 2.5.0: the Colours panel and its link are gone
    app.settings.update({"always_clock": True, "corner_clock_size": "regular", "info_colours": "follow"})


def test_feeds_pages_on_a_board_with_stored_settings(tmp_path):
    """2.2.1: a board upgraded from 2.1.0 has the main clock's height stored as a number."""
    import json
    from rpi2dmd_plus.settings import Settings, DEFAULTS
    assert DEFAULTS["clock_size"] == 16 and DEFAULTS["corner_clock_size"] == "regular"
    for stored, want in (({"clock_size": 20, "schema": 2}, 20), ({"clock_size": "large", "schema": 3}, 16)):
        p = tmp_path / ("s%s.json" % want)
        p.write_text(json.dumps(stored))
        s = Settings(str(p))
        s.load()
        assert s["clock_size"] == want and s["corner_clock_size"] == "regular"
