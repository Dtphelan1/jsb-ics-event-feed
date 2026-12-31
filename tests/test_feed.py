import json, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import icalendar
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import jsb_feed as jf

NOW = datetime(2026, 12, 30, 17, tzinfo=timezone.utc)
NAV = '<nav><ul><li><a href="https://www.japansocietyboston.org/events">Events</a></li></ul></nav>'


def page(title, when, where="Bow Market, Somerville", intro="A long enough introduction to the event for readers.",
         about="", register="https://example.org/r", image=False, ld=""):
    return f"""<html><head>{ld}<script>var x="Time & Location";</script></head><body>{NAV}<main>
    <section><h1>{title}</h1><div><p>Sat, Jan 16</p><span>|</span><p>Somewhere</p></div><p>{intro}</p>
    <a href="{register}"><span>Register</span></a>{f'<img alt="{title}" src="x">' if image else ''}</section>
    <div><h2>Time &amp; Location</h2><div><p>{when}</p><p>{where}</p></div></div>
    {f'<h2>About the event</h2><div><p>{about}</p></div>' if about else ''}
    <a href="https://www.japansocietyboston.org/events">&lt; Back to Events</a></main><footer><p>© 2026</p></footer></body></html>"""


# Text copied from real pages on 2026-12-30.
REAL = {
    "japanese-new-year-celebration-2027": page("Japanese New Year Celebration 2027", "Jan 16, 2027, 12:00 PM – 4:00 PM", image=True),
    "shinnenkai": page("Connect with JSB! – Shinnenkai 2027", "Feb 02, 2027, 6:00 PM – 8:00 PM", image=True,
        intro="JSB welcomes all members to join us for a new year social. (Open to JSB Members only)",
        about="Cancellation is permitted prior to January 25th. Registration closes on January 28th or when capacity is reached."),
    "boston-stationery-festival": page("Boston Stationery Festival", "Oct 09, 2027, 9:00 AM – Oct 10, 2027, 6:00 PM"),
    "yamato": page("YAMATO: The Drummers of Japan", "Feb 12, 2027, 8:00 PM – Feb 13, 2027, 10:00 PM"),
    "joya-e": page("Joya-e (除夜会)", "Dec 31, 2026, 6:00 PM – Jan 01, 2027, 12:30 AM"),
    "stanley": page("Stanley Clarke &amp; Hiromi", "Apr 11, 2027, 5:00 PM"),
    "origami": page("Origami Unfolded", "Dec 09, 2026, 10:00 AM – Sep 17, 2028, 5:00 PM"),
    "culinary": page("Culinary Adventure in Tokyo, Japan", "Jan 17, 2027, 8:00 AM – Jan 24, 2027, 5:00 PM"),
    "old": page("Old thing", "Mar 01, 2026, 5:00 PM"),
}
LISTING = f"""<body>{NAV}<h1>Hosted / Sponsored by JSB</h1><ul>
<li><a href="{jf.SITE}/event-details/shinnenkai">Connect with JSB! – Shinnenkai 2027</a></li>
<li><a href="http://www.japansocietyboston.org/boston-stationery-festival">Boston Stationery Festival</a></li></ul>
<h1>From Our Friends</h1><ul><li><a href="https://x.org">Origami Unfolded</a><a href="https://x.org">Learn More</a></li></ul></body>"""


class Site:
    def __init__(self, pages=REAL):
        self.pages, self.lastmod, self.hidden = dict(pages), "2026-12-16", set()

    def __call__(self, url):
        if url == jf.LISTING_URL:
            return LISTING
        if url == jf.SITEMAP_URL:
            urls = "".join(f"<url><loc>{jf.SITE}/event-details/{s}</loc><lastmod>{self.lastmod}</lastmod></url>"
                           f"<url><loc>{jf.SITE}/event-details/{s}/form</loc><lastmod>{self.lastmod}</lastmod></url>"
                           for s in self.pages if s not in self.hidden)
            return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return self.pages.get(url.rsplit("/", 1)[1])


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "x"); monkeypatch.setenv("EMAIL_TO", "me@example.org")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    class World:
        site, sent, broken = Site(), [], False
        def send(self, *message):
            if self.broken: raise RuntimeError("down")
            self.sent.append(message)
        def day(self, n=0, **kw):
            before = len(self.sent)
            self.code = jf.run(tmp_path, NOW + timedelta(days=n), get=self.site, send=self.send, delay=0, **kw)
            return self.sent[before:]
        def ics(self, feed):
            cal = icalendar.Calendar.from_ical((tmp_path / "public" / f"{feed}.ics").read_bytes())
            return {str(e["summary"]): e for e in cal.walk("VEVENT")}
        @property
        def state(self): return json.loads((tmp_path / "state/events.json").read_text())
        root = tmp_path
    return World()


@pytest.mark.parametrize("text,start,end", [
    ("Jan 16, 2027, 12:00 PM – 4:00 PM", "2027-01-16T12:00:00-05:00", "2027-01-16T16:00:00-05:00"),
    ("Apr 11, 2027, 5:00 PM", "2027-04-11T17:00:00-04:00", None),
    ("Dec 31, 2026, 6:00 PM – Jan 01, 2027, 12:30 AM", "2026-12-31T18:00:00-05:00", "2027-01-01T00:30:00-05:00"),
    ("Jan 16, 2027, 7:00\u202fPM EST – 8:00\u202fPM EST", "2027-01-16T19:00:00-05:00", "2027-01-16T20:00:00-05:00"),
    ("Jan 16, 2027, 7:00 PM GMT+9 – 8:00 PM GMT+9", "2027-01-16T19:00:00+09:00", "2027-01-16T20:00:00+09:00"),
    ("Jan 16, 2027, 9:00 PM – 1:00 AM", "2027-01-16T21:00:00-05:00", "2027-01-17T01:00:00-05:00"),
])
def test_dates(text, start, end):
    got = jf.parse_when(text)
    assert got[0].isoformat() == start and (got[1].isoformat() if got[1] else None) == end


def test_page_details():
    ev = jf.parse_event(REAL["shinnenkai"], "u")
    assert ev["members"] and ev["location"] == "Bow Market, Somerville" and ev["register"] == "https://example.org/r"
    assert ev["deadline"] == "Registration closes on January 28th or when capacity is reached."
    assert not jf.parse_event(REAL["stanley"], "u")["members"]


def test_json_ld_fallback():
    ld = '<script type="application/ld+json">{"@type":"Event","name":"X","startDate":"2027-01-16T17:00:00Z","endDate":"2027-01-16T19:00:00Z","location":{"@type":"Place","name":"Hall"}}</script>'
    ev = jf.parse_event(page("X", "soon", ld=ld), "u")
    assert ev["start"] == "2027-01-16T12:00:00-05:00" and ev["location"] == "Hall"


def test_first_run_feeds(world):
    mails = world.day()
    assert world.code == 0 and len(mails) == 1 and "feed is running" in mails[0][0]
    assert "Origami" not in mails[0][1] and "Old thing" not in mails[0][1]
    jsb, partners, runs = (world.ics(f) for f in jf.FEEDS)
    assert set(jsb) == {"Japanese New Year Celebration 2027", "[Members] Connect with JSB! – Shinnenkai 2027",
                        "Boston Stationery Festival (day 1 of 2)", "Boston Stationery Festival (day 2 of 2)"}
    assert jsb["Japanese New Year Celebration 2027"].start == datetime(2027, 1, 16, 17, tzinfo=timezone.utc)
    assert jsb["Boston Stationery Festival (day 2 of 2)"].start == datetime(2027, 10, 10, 13, tzinfo=timezone.utc)
    assert partners["YAMATO: The Drummers of Japan (day 2 of 2)"].end == datetime(2027, 2, 14, 3, tzinfo=timezone.utc)
    assert "Stanley Clarke & Hiromi" in partners and "Joya-e (除夜会)" in partners
    assert runs["Last week: Origami Unfolded"].start == date(2028, 9, 11)
    assert runs["Last week: Origami Unfolded"].end == date(2028, 9, 18)
    assert runs["Culinary Adventure in Tokyo, Japan"].end == date(2027, 1, 25)
    raw = (world.root / "public/partners.ics").read_bytes()
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))


def test_quiet_day_changes_nothing(world):
    world.day(); before = (world.root / "public/jsb.ics").read_bytes()
    assert world.day(1) == [] and (world.root / "public/jsb.ics").read_bytes() == before


def test_new_then_reminder_once(world):
    world.day()
    world.site.pages["talk"] = page("Sake <b>&amp;</b> Talk", "Mar 20, 2027, 6:00 PM – 7:00 PM")
    mail, = world.day(1)
    assert mail[0] == "JSB: 1 new event" and "Sake &amp; Talk" in mail[1]
    assert world.day(2) == []
    subjects = [(n, m[0]) for n in range(3, 85) for m in world.day(n)]
    talk = (date(2027, 3, 20) - date(2026, 12, 30)).days - 30
    assert (talk, "JSB: 1 sign-up reminder") in subjects
    assert sum("Sake &amp; Talk" in m[1] for m in world.sent) == 2


def test_late_posting_is_not_reminded_again(world):
    world.day()
    world.site.pages["soon"] = page("Soon", "Jan 20, 2027, 6:00 PM – 7:00 PM")
    world.day(1); [world.day(n) for n in range(2, 25)]
    assert sum(">Soon<" in m[1] for m in world.sent) == 1


def test_time_change_and_cancel(world):
    world.day(); uid = world.ics("partners")["Stanley Clarke & Hiromi"]["uid"]
    world.site.pages["stanley"] = page("Stanley Clarke &amp; Hiromi", "Apr 12, 2027, 7:00 PM")
    mail, = world.day(1)
    assert "1 change" in mail[0] and "was Sun, Apr 11, 2027, 5:00 PM" in mail[1]
    entry = world.ics("partners")["Stanley Clarke & Hiromi"]
    assert entry["uid"] == uid and entry["sequence"] == 1
    world.site.pages["stanley"] = page("CANCELED: Stanley Clarke &amp; Hiromi", "Apr 12, 2027, 7:00 PM")
    assert "Cancelled" in world.day(2)[0][1]
    assert world.ics("partners")["CANCELED: Stanley Clarke & Hiromi"]["status"] == "CANCELLED"


def test_removed_renamed_and_delisted(world):
    world.day(); uid = world.ics("partners")["Stanley Clarke & Hiromi"]["uid"]
    world.site.hidden.add("stanley")                                    # delisted but page still up: keep
    assert world.day(1) == [] and "Stanley Clarke & Hiromi" in world.ics("partners")
    world.site.pages["hiromi-2"] = world.site.pages.pop("stanley")      # renamed: same identity, no email
    assert world.day(2) == [] and world.ics("partners")["Stanley Clarke & Hiromi"]["uid"] == uid
    del world.site.pages["hiromi-2"]
    mail, = world.day(3)
    assert "1 removed" in mail[0] and "Stanley Clarke & Hiromi" not in world.ics("partners")


def test_past_events_stay(world):
    world.day(); world.day(40)
    del world.site.pages["japanese-new-year-celebration-2027"]
    world.day(41)
    assert "Japanese New Year Celebration 2027" in world.ics("jsb")


@pytest.mark.parametrize("breakage", ["empty", "redesign", "shrunk", "down"])
def test_broken_site_keeps_old_feeds(world, breakage):
    world.day(); before = {f: f.read_bytes() for f in world.root.rglob("*") if f.is_file()}
    if breakage == "empty": world.site.pages = {}
    if breakage == "redesign": world.site.pages = {s: "<html><body><h1>New look</h1></body></html>" for s in REAL}
    if breakage == "shrunk": world.site.pages = {"stanley": REAL["stanley"]}
    if breakage == "down":
        def site(url): raise jf.SiteProblem("down")
        world.site = site
    assert world.day(1) == [] and world.code == 1
    assert before == {f: f.read_bytes() for f in world.root.rglob("*") if f.is_file()}


def test_one_bad_page_is_reported_once(world):
    world.day(); world.site.pages["odd"] = "<h1>Odd</h1>"
    mail, = world.day(1)
    assert "could not be read" in mail[0] and world.day(2) == []


def test_email_failure_retries(world):
    world.day(); world.broken = True
    world.site.pages["talk"] = page("Talk", "Mar 20, 2027, 6:00 PM – 7:00 PM")
    assert world.day(1) == [] and world.code == 2 and "Talk" in world.ics("partners")
    world.broken = False
    assert world.day(2)[0][0] == "JSB: 1 new event"


def test_tbd_waits_for_a_date(world):
    world.day(); world.site.pages["tbd"] = page("Later", "Date and time is TBD")
    assert world.day(1) == []
    world.site.pages["tbd"] = page("Later", "Mar 20, 2027, 6:00 PM – 7:00 PM")
    assert "1 new event" in world.day(2)[0][0]


def test_dry_run_writes_nothing(world):
    assert world.day(dry_run=True) == [] and list(world.root.iterdir()) == []


def test_no_email_address_in_output(world):
    world.day()
    assert b"me@example.org" not in b"".join(f.read_bytes() for f in world.root.rglob("*") if f.is_file())


def test_resend_errors_hide_addresses(monkeypatch):
    import io, urllib.error
    monkeypatch.setenv("RESEND_API_KEY", "x"); monkeypatch.setenv("EMAIL_TO", "me@example.org")
    def refuse(*a, **k):
        raise urllib.error.HTTPError("u", 403, "no", {}, io.BytesIO(b'{"message":"only to your own address (real@example.org)."}'))
    monkeypatch.setattr(jf.urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError) as err:
        jf.send_email("s", "b")
    assert "403" in str(err.value) and "@" not in str(err.value)
