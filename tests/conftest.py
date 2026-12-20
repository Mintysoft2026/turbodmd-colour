"""Tests written before 2.5.0 feed readings in and expect them on the panel. From 2.5.0 a reading
the board has not met arrives switched off (tests/test_v25.py checks that), so for those older
tests a new reading is met the way 2.4.0 met it: on, unless the 24 squares are already full."""
import pytest

from rpi2dmd_plus import feed

OLDER = {"test_feed", "test_web", "test_v23", "test_v24", "test_home_assistant", "test_api", "test_core", "test_family"}


@pytest.fixture(autouse=True)
def readings_arrive_as_before_2_5_0(request, monkeypatch):
    if request.module.__name__ not in OLDER:
        return

    def meet(self, key, park=False):
        s = self.app.settings
        if park and key not in s["feed_items_off"]:
            s.update({"feed_items_off": list(s["feed_items_off"]) + [key]})

    monkeypatch.setattr(feed.Feed, "_meet", meet)
