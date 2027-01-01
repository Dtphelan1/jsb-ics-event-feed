import json
from datetime import timedelta

import icalendar
import pytest
from fakes import NOW, Site

from jsb_feed.pipeline import run


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Whole runs against the fake site: world.day(n) is the run n days after NOW and returns its mail."""
    monkeypatch.setenv("RESEND_API_KEY", "x")
    monkeypatch.setenv("EMAIL_TO", "me@example.org")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    class World:
        site, sent, broken = Site(), [], False

        def send(self, *message):
            if self.broken:
                raise RuntimeError("down")
            self.sent.append(message)

        def day(self, n=0, **kw):
            before = len(self.sent)
            self.code = run(
                tmp_path, NOW + timedelta(days=n), get=self.site, send=self.send, delay=0, **kw
            )
            return self.sent[before:]

        def ics(self, feed):
            cal = icalendar.Calendar.from_ical((tmp_path / "public" / f"{feed}.ics").read_bytes())
            return {str(e["summary"]): e for e in cal.walk("VEVENT")}

        @property
        def state(self):
            return json.loads((tmp_path / "state/events.json").read_text())

        root = tmp_path

    return World()
