"""The calendar files, and how they follow the site from day to day."""

from datetime import UTC, date, datetime

from fakes import page

from jsb_feed.config import FEEDS


def test_first_run_feeds(world):
    mails = world.day()
    assert world.code == 0 and len(mails) == 1 and "feed is running" in mails[0][0]
    assert "Origami" not in mails[0][1] and "Old thing" not in mails[0][1]
    jsb, partners, runs = (world.ics(f) for f in FEEDS)
    assert set(jsb) == {
        "Japanese New Year Celebration 2027",
        "[Members] Connect with JSB! – Shinnenkai 2027",
        "Boston Stationery Festival (day 1 of 2)",
        "Boston Stationery Festival (day 2 of 2)",
    }
    assert jsb["Japanese New Year Celebration 2027"].start == datetime(2027, 1, 16, 17, tzinfo=UTC)
    assert jsb["Boston Stationery Festival (day 2 of 2)"].start == datetime(
        2027, 10, 10, 13, tzinfo=UTC
    )
    assert partners["YAMATO: The Drummers of Japan (day 2 of 2)"].end == datetime(
        2027, 2, 14, 3, tzinfo=UTC
    )
    assert "Stanley Clarke & Hiromi" in partners and "Joya-e (除夜会)" in partners
    assert runs["Last week: Origami Unfolded"].start == date(2028, 9, 11)
    assert runs["Last week: Origami Unfolded"].end == date(2028, 9, 18)
    assert runs["Culinary Adventure in Tokyo, Japan"].end == date(2027, 1, 25)
    raw = (world.root / "public/partners.ics").read_bytes()
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))


def test_quiet_day_changes_nothing(world):
    world.day()
    before = (world.root / "public/jsb.ics").read_bytes()
    assert world.day(1) == [] and (world.root / "public/jsb.ics").read_bytes() == before


def test_time_change_and_cancel(world):
    world.day()
    uid = world.ics("partners")["Stanley Clarke & Hiromi"]["uid"]
    world.site.pages["stanley"] = page("Stanley Clarke &amp; Hiromi", "Apr 12, 2027, 7:00 PM")
    (mail,) = world.day(1)
    assert "1 change" in mail[0] and "was Sun, Apr 11, 2027, 5:00 PM" in mail[1]
    entry = world.ics("partners")["Stanley Clarke & Hiromi"]
    assert entry["uid"] == uid and entry["sequence"] == 1
    world.site.pages["stanley"] = page(
        "CANCELED: Stanley Clarke &amp; Hiromi", "Apr 12, 2027, 7:00 PM"
    )
    assert "Cancelled" in world.day(2)[0][1]
    assert world.ics("partners")["CANCELED: Stanley Clarke & Hiromi"]["status"] == "CANCELLED"


def test_removed_renamed_and_delisted(world):
    world.day()
    uid = world.ics("partners")["Stanley Clarke & Hiromi"]["uid"]
    world.site.hidden.add("stanley")  # delisted but page still up: keep
    assert world.day(1) == [] and "Stanley Clarke & Hiromi" in world.ics("partners")
    world.site.pages["hiromi-2"] = world.site.pages.pop(
        "stanley"
    )  # renamed: same identity, no email
    assert world.day(2) == [] and world.ics("partners")["Stanley Clarke & Hiromi"]["uid"] == uid
    del world.site.pages["hiromi-2"]
    (mail,) = world.day(3)
    assert "1 removed" in mail[0] and "Stanley Clarke & Hiromi" not in world.ics("partners")


def test_past_events_stay(world):
    world.day()
    world.day(40)
    del world.site.pages["japanese-new-year-celebration-2027"]
    world.day(41)
    assert "Japanese New Year Celebration 2027" in world.ics("jsb")


def test_tbd_waits_for_a_date(world):
    world.day()
    world.site.pages["tbd"] = page("Later", "Date and time is TBD")
    assert world.day(1) == []
    world.site.pages["tbd"] = page("Later", "Mar 20, 2027, 6:00 PM – 7:00 PM")
    assert "1 new event" in world.day(2)[0][0]
