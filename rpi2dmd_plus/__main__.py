"""Start TurboDMD Colour:  python3 -m rpi2dmd_plus [--simulate]

On the Pi the systemd service runs it as root (the LED library needs the GPIO pins).
--simulate runs it on any computer without the panel: open http://localhost:8080 to see
the web pages and a live picture of the screen.
"""
import argparse
import signal
import sys
import time

from . import APP_NAME, VERSION, startup
from .app import App


def main(argv=None):
    p = argparse.ArgumentParser(prog="rpi2dmd_plus", description=APP_NAME)
    p.add_argument("--state-dir", default="/var/lib/rpi2dmd-plus", help="settings, scores and logs")
    p.add_argument("--media-dir", default="/media/rpi2dmd", help="gif/ and fonts/ folders (the old data partition)")
    p.add_argument("--root", default="/opt/rpi2dmd-plus", help="where the versions are installed")
    p.add_argument("--simulate", action="store_true", help="no panel, no Wi-Fi changes (for testing on a PC)")
    p.add_argument("--web-port", type=int, default=None)
    p.add_argument("--api-port", type=int, default=7000)      # no longer used (2.6.0); accepted so old start commands still work
    p.add_argument("--version", action="version", version="%s %s" % (APP_NAME, VERSION))
    a = p.parse_args(argv)
    startup.mark("program loaded")
    web_port = a.web_port or (8080 if a.simulate else 80)
    app = App(a.state_dir, a.media_dir, simulate=a.simulate, web_port=web_port, api_port=a.api_port, root=a.root)

    def stop(*_):
        app.log.add("Stopping")
        app.engine.stop()
        time.sleep(0.2)
        app.backend.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    app.start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
