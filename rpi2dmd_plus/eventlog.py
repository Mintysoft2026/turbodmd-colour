"""Event log for the Diagnostics page: newest events in memory plus a small file on disk."""
import collections
import os
import threading
import time

KEEP = 200          # events kept (the Runboard kept 40)


class EventLog:
    def __init__(self, path=None):
        self.path = path
        self._lock = threading.Lock()
        self._lines = collections.deque(maxlen=KEEP)
        if path:
            try:
                with open(path) as f:
                    for line in f.read().splitlines()[-KEEP:]:
                        self._lines.append(line)
            except OSError:
                pass

    def add(self, text):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(text)
        print(line, flush=True)        # also goes to the systemd journal
        with self._lock:
            self._lines.append(line)
            if self.path:
                try:
                    with open(self.path, "a") as f:
                        f.write(line + "\n")
                    if os.path.getsize(self.path) > 256 * 1024:
                        with open(self.path, "w") as f:
                            f.write("\n".join(self._lines) + "\n")
                except OSError:
                    pass

    def lines(self, n=KEEP):
        with self._lock:
            return list(self._lines)[-n:]
