"""The panel library's options, out of the settings. By itself so that dot.py needs nothing else loaded."""
import shlex


def options(s, RGBMatrixOptions):
    o = RGBMatrixOptions()
    o.rows, o.cols = int(s["panel_rows"]), int(s["panel_cols"])
    o.chain_length, o.parallel = int(s["panel_chain"]), int(s["panel_parallel"])
    o.hardware_mapping = s["hardware_mapping"] or "regular"
    o.gpio_slowdown = int(s["gpio_slowdown"])
    o.pwm_bits = int(s["pwm_bits"])
    o.pwm_lsb_nanoseconds = int(s["pwm_lsb_ns"])
    o.multiplexing = int(s["multiplexing"])
    o.row_address_type = int(s["row_addr_type"])
    o.led_rgb_sequence = s["rgb_order"] or "RGB"
    o.scan_mode = int(s["scan_mode"])
    o.disable_hardware_pulsing = bool(s["disable_hw_pulsing"])
    o.inverse_colors = bool(s["inverse_colors"])
    if s["panel_type"]:
        o.panel_type = s["panel_type"]
    if s["pixel_mapper"]:
        o.pixel_mapper_config = s["pixel_mapper"]
    if int(s["limit_refresh_hz"] or 0) > 0:
        o.limit_refresh_rate_hz = int(s["limit_refresh_hz"])
    o.brightness = 100
    o.drop_privileges = False      # we need to keep reading settings and pictures
    extra = (s["led_extra_options"] or "").strip()
    if extra:
        # "--led-xyz=1" style options from the Display page, for anything not listed above
        for tok in shlex.split(extra):
            if tok.startswith("--led-") and "=" in tok:
                k, v = tok[6:].split("=", 1)
                attr = k.replace("-", "_")
                if hasattr(o, attr):
                    try:
                        setattr(o, attr, type(getattr(o, attr))(v))
                    except (TypeError, ValueError):
                        setattr(o, attr, v)
    return o


def one_panel(size, o):
    """(columns, rows) of one panel. A pixel mapper that changes the shape leaves only halves to go by."""
    W, H = size
    plain = W == o.cols * o.chain_length and H == o.rows * o.parallel
    return (o.cols, o.rows) if plain else (max(1, W // 2), H)


def where(x, y, size, panel, swap, picture):
    """Where one light of the picture is on panels wired or fitted the other way round: backend.as_fitted for a single dot."""
    (W, H), (cols, rows) = size, panel
    if picture == "upside":
        x, y = W - 1 - x, H - 1 - y
    elif picture in ("left", "right"):
        x0 = 0 if picture == "left" else W - cols
        if x0 <= x < x0 + cols:
            x, y = 2 * x0 + cols - 1 - x, y // rows * rows + rows - 1 - y % rows
    if swap and W > cols:
        x = W - cols - x // cols * cols + x % cols
    return x, y
