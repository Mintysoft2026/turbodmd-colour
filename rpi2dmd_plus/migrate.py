"""Import the old RPI2DMD settings (Config/config.txt on its data partition) once.
The Wi-Fi password and API keys are never imported."""
import os

ALIGN = {str(i): i for i in range(9)}


def find_old_config(media_dir):
    for d in ("Config", "config", "CONFIG"):
        p = os.path.join(media_dir, d, "config.txt")
        if os.path.exists(p):
            return p
    return None


def parse(path):
    vals = {}
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            k, sep, v = line.strip().partition("=")
            if sep:
                vals[k.strip()] = v.strip()
    return vals


def _i(v, d):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return d


def convert(old):
    """Old config.txt keys -> TurboDMD Colour settings."""
    s = {}
    if "Panel_XSize" in old:
        s.update(panel_cols=_i(old.get("Panel_XSize"), 64), panel_rows=_i(old.get("Panel_YSize"), 32),
                 panel_chain=_i(old.get("Panel_XNumber"), 2), panel_parallel=_i(old.get("Panel_YNumber"), 1),
                 gpio_slowdown=_i(old.get("GPIO_Slowdown"), 2), rgb_order=old.get("RGB_Order", "RGB") or "RGB",
                 pwm_bits=_i(old.get("PWM_Bits"), 11), multiplexing=_i(old.get("LED_Multiplexing"), 0),
                 row_addr_type=_i(old.get("LED_Rowaddrtype"), 0))
    hb = [old.get("Panel_Brightness_%d" % h) for h in range(24)]
    if all(v is not None for v in hb):
        s["hourly_brightness"] = [max(0, min(100, _i(v, 30))) for v in hb]
        s["schedule_on"], s["schedule_mode"] = True, "hourly"
    cats = [v for k, v in old.items() if k.startswith("Gif_Cat_") and v and v != "disabled"]
    if any(k.startswith("Gif_Cat_") for k in old):
        s["gif_categories"] = cats
    for kind, pre in (("clock", "Clock_"), ("date", "Date_")):
        if pre + "Format" not in old:
            continue
        s[kind + "_format"] = old[pre + "Format"]
        s[kind + "_secs"] = _i(old.get(pre + "Display_Time"), 3000) / 1000.0
        s[kind + "_x"] = _i(old.get(pre + "Xpos"), 1)
        s[kind + "_y"] = _i(old.get(pre + "Ypos"), 1)
        s[kind + "_align"] = _i(old.get(pre + "Alignement"), 4)
        if old.get(pre + "Font"):
            s[kind + "_font"] = old[pre + "Font"]
        s[kind + "_size"] = _i(old.get(pre + "Font_Size"), 16)
        pat = old.get(pre + "Font_Pattern", "")
        if pat:
            s[kind + "_pattern"] = pat
            s[kind + "_fill"] = "pattern"
        s[kind + "_background"] = old.get(pre + "Background", "None") or "None"
    if old.get("Date_Locale"):
        s["date_locale"] = old["Date_Locale"]
    if old.get("Clock_TZ"):
        s["timezone"] = old["Clock_TZ"]
    for new, oldk in (("gif_on", "Gif_Active"), ("clock_on", "Clock_Active"), ("date_on", "Date_Active"),
                      ("weather_screen_on", "Weather_Active")):
        if oldk in old:
            s[new] = old[oldk] != "0"
    if "Weather_Display_Time" in old:
        s["info_secs"] = max(3, _i(old["Weather_Display_Time"], 3500) / 1000.0)
    if old.get("Weather_Text_color"):
        r, g, b = (list(map(lambda x: _i(x, 255), old["Weather_Text_color"].split(","))) + [255, 255, 255])[:3]
        s["weather_text_colour"] = "#%02x%02x%02x" % (r, g, b)
    if old.get("OpenWeather_ZipCode"):
        s["weather_postcode"] = old["OpenWeather_ZipCode"]
    if old.get("Network_name"):
        s["hostname"] = old["Network_name"].lower()
    # never: Wifi_ssid, Wifi_psk, OpenWeather_ID (an API key)
    # 2.5.0: one brightness and a dark period, and a clock that is always in the middle in its
    # own colour. Hours the old table had at 0 become the dark period; the levels are not kept.
    from .settings import _old_dark_period
    dark = _old_dark_period(s)
    for k in ("hourly_brightness", "schedule_on", "schedule_mode", "clock_secs", "clock_x", "clock_y", "clock_align",
              "clock_pattern", "clock_fill", "clock_background", "clock_font", "clock_size"):
        s.pop(k, None)
    if dark:
        s["dark_on"], s["dark_from"], s["dark_to"] = True, dark[0], dark[1]
    if "clock_format" in s:
        s["clock_format"] = "%H:%M" if any(c in s["clock_format"] for c in ("%H", "%k", "%R", "%T")) else "%l:%M %p"
    return s


def import_once(app):
    """Import the old settings the first time the app finds them."""
    done = os.path.join(app.state_dir, "imported-old-settings")
    if os.path.exists(done):
        return False
    p = find_old_config(app.media_dir)
    if not p:
        return False
    try:
        new = convert(parse(p))
        new.pop("hostname", None)          # the new name is turbodmd, not the old card's name
        app.settings.update(new)
        with open(done, "w") as f:
            f.write(p + "\n")
        app.log.add("Imported the old RPI2DMD settings from " + p)
        return True
    except Exception as e:
        app.log.add("Couldn't import the old settings: %s" % e)
        return False
