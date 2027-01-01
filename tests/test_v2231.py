"""2.23.1: /files/copy hands the animation folders to the TurboDMD card maker. Tried on a brand-new and on upgraded boards."""
import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

from test_v220 import b  # noqa: F401  (new and upgraded board)


def ask(b, signed=True, **q):  # noqa: F811
    import base64
    r = urllib.request.Request(b.base + "/files/copy?" + urllib.parse.urlencode(q))
    if signed:
        r.add_header("Authorization", "Basic " + base64.b64encode(("admin:" + b.pw).encode()).decode())
    return urllib.request.urlopen(r).read()


def test_copy(b):  # noqa: F811
    gif = b.app.media_dir + "/gif"
    import os
    os.makedirs(gif + "/Pin & Ball/More")
    os.makedirs(gif + "/Empty")
    for name, data in (("Pin & Ball/Fire #1.gif", b"GIF89a1"), ("Pin & Ball/More/caf\u00e9.gif", b"GIF89a2"), ("loose.gif", b"GIF89a3"), ("Pin & Ball/notes.txt", b"no")):
        with open(os.path.join(gif, name), "wb") as f:
            f.write(data)
    b.app.library.scan()
    assert json.loads(ask(b)) == {"folders": [{"name": "(no folder)", "count": 1}, {"name": "Pin & Ball", "count": 2}]}
    assert json.loads(ask(b, f="Pin & Ball")) == {"files": ["Fire #1.gif", "More/caf\u00e9.gif"]}
    assert ask(b, f="Pin & Ball", g="Fire #1.gif") == b"GIF89a1" and ask(b, f="Pin & Ball", g="More/caf\u00e9.gif") == b"GIF89a2"
    assert json.loads(ask(b, f="(no folder)")) == {"files": ["loose.gif"]} and ask(b, f="(no folder)", g="loose.gif") == b"GIF89a3"
    assert json.loads(ask(b, f="Nowhere")) == {"files": []}
    for q in ({"f": "Pin & Ball", "g": "../loose.gif"}, {"f": "Pin & Ball", "g": "notes.txt"}, {"f": "../..", "g": "settings.json"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            ask(b, **q)
        assert e.value.code == 404
    with pytest.raises(urllib.error.HTTPError) as e:
        ask(b, signed=False)
    assert e.value.code == 401
