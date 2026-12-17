#!/usr/bin/env python3
"""Turns a release-notes file into the one-line summary that goes in latest.json.

Reads the notes on standard input and prints the first few bullet points joined with "; ".
A bullet that runs over several lines in the file is kept whole (the old one-line sed kept
only its first line, so the feed showed sentences cut off in the middle).

  python3 scripts/feed_notes.py < release-notes/v2.0.0.md
"""
import re
import sys

MAX_BULLETS = 5
MAX_CHARS = 600


def summary(text, max_bullets=MAX_BULLETS, max_chars=MAX_CHARS):
    bullets, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^[-*] +(.*)$", line)
        if m:
            cur = [m.group(1).strip()]
            bullets.append(cur)
        elif cur is not None and line[:1] in (" ", "\t") and line.strip():
            cur.append(line.strip())            # the bullet carries on
        else:
            cur = None                          # blank line, heading or plain paragraph
    out = []
    for b in bullets[:max_bullets]:
        t = re.sub(r"\*\*|`", "", " ".join(b))  # plain words: the board shows it as text
        out.append(t.rstrip(".;"))
    s = "; ".join(out)
    if len(s) > max_chars:
        s = s[:max_chars - 3].rsplit(" ", 1)[0] + "..."
    return s


if __name__ == "__main__":
    print(summary(sys.stdin.read()))
