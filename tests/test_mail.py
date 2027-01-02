"""What the email says, how it is laid out, and when it is sent."""

from datetime import date

import pytest
from fakes import page

from jsb_feed.mail import build_map_url


def test_email_sections_by_host(world):
    ((_, body),) = world.day()
    order = [
        ">JSB events<",
        "Shinnenkai 2027",
        "Boston Stationery Festival",
        ">JSB partner events<",
        "Joya-e",
        "YAMATO",
        "Stanley Clarke",
    ]
    spots = [body.index(text) for text in order]
    assert spots == sorted(spots) and body.count("<h3") == 2
    world.site.pages["talk"] = page("Sake Talk", "Mar 20, 2027, 6:00 PM")
    ((_, body),) = world.day(1)
    assert ">JSB partner events<" in body and ">JSB events<" not in body  # no empty section


@pytest.mark.parametrize(
    "when,line",
    [
        ("Mar 20, 2027, 3:59 PM", "☀️ Sat, Mar 20, 2027, 3:59 PM"),
        ("Mar 20, 2027, 4:00 PM", "🌇 Sat, Mar 20, 2027, 4:00 PM"),
        (
            "Mar 20, 2027, 9:00 AM – Mar 21, 2027, 6:00 PM",
            "☀️ Sat, Mar 20, 2027 – Sun, Mar 21, 2027, 9:00 AM",
        ),
        ("Mar 20, 2027, 12:00 AM – 11:59 PM", "Sat, Mar 20, 2027"),
    ],
)
def test_email_time_marker(world, when, line):
    world.day()
    world.site.pages["talk"] = page("Sake Talk", when)
    ((_, body),) = world.day(1)
    assert f"Sake Talk</a><br>\n{line}" in body


@pytest.mark.parametrize(
    "title,shown",
    [
        ("JSB Book Club: The Wild Geese", "JSB Book Club: The Wild Geese 📖"),
        ("JSB Film Club: The Funeral (1984)", "JSB Film Club: The Funeral (1984) 🎬"),
        ("JSB Movie Club: Ran", "JSB Movie Club: Ran 🎬"),
        ("Book Clubhouse Tour", "Book Clubhouse Tour"),
    ],
)
def test_email_title_emoji(world, title, shown):
    world.day()
    world.site.pages["club"] = page(title, "Mar 20, 2027, 6:00 PM")
    ((_, body),) = world.day(1)
    assert f">{shown}</a>" in body


def test_map_links(world):
    ((_, body),) = world.day()
    assert (
        '<br>Bow Market, Somerville - <a href="https://www.google.com/maps/search/'
        '?api=1&amp;query=Bow+Market%2C+Somerville">Google Maps</a>'
    ) in body
    assert (
        build_map_url("Online") is None
        and build_map_url("Japan") is None
        and build_map_url("") is None
    )


def test_new_then_reminder_once(world):
    world.day()
    world.site.pages["talk"] = page("Sake <b>&amp;</b> Talk", "Mar 20, 2027, 6:00 PM – 7:00 PM")
    (mail,) = world.day(1)
    assert mail[0] == "JSB: 1 new event" and "Sake &amp; Talk" in mail[1]
    assert world.day(2) == []
    subjects = [(n, m[0]) for n in range(3, 85) for m in world.day(n)]
    talk = (date(2027, 3, 20) - date(2026, 12, 30)).days - 30
    assert (talk, "JSB: 1 sign-up reminder") in subjects
    assert sum("Sake &amp; Talk" in m[1] for m in world.sent) == 2


def test_late_posting_is_not_reminded_again(world):
    world.day()
    world.site.pages["soon"] = page("Soon", "Jan 20, 2027, 6:00 PM – 7:00 PM")
    world.day(1)
    [world.day(n) for n in range(2, 25)]
    assert sum(">Soon<" in m[1] for m in world.sent) == 1
