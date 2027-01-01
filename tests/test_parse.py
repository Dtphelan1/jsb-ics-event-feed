"""Reading dates and details from single pages."""

import pytest
from fakes import REAL, page

from jsb_feed.parse import parse_event, parse_when


@pytest.mark.parametrize(
    "text,start,end",
    [
        (
            "Jan 16, 2027, 12:00 PM – 4:00 PM",
            "2027-01-16T12:00:00-05:00",
            "2027-01-16T16:00:00-05:00",
        ),
        ("Apr 11, 2027, 5:00 PM", "2027-04-11T17:00:00-04:00", None),
        (
            "Dec 31, 2026, 6:00 PM – Jan 01, 2027, 12:30 AM",
            "2026-12-31T18:00:00-05:00",
            "2027-01-01T00:30:00-05:00",
        ),
        (
            "Jan 16, 2027, 7:00\u202fPM EST – 8:00\u202fPM EST",
            "2027-01-16T19:00:00-05:00",
            "2027-01-16T20:00:00-05:00",
        ),
        (
            "Jan 16, 2027, 7:00 PM GMT+9 – 8:00 PM GMT+9",
            "2027-01-16T19:00:00+09:00",
            "2027-01-16T20:00:00+09:00",
        ),
        (
            "Jan 16, 2027, 9:00 PM – 1:00 AM",
            "2027-01-16T21:00:00-05:00",
            "2027-01-17T01:00:00-05:00",
        ),
    ],
)
def test_dates(text, start, end):
    got = parse_when(text)
    assert got[0].isoformat() == start and (got[1].isoformat() if got[1] else None) == end


def test_page_details():
    ev = parse_event(REAL["shinnenkai"], "u")
    assert (
        ev["members"]
        and ev["location"] == "Bow Market, Somerville"
        and ev["register"] == "https://example.org/r"
    )
    assert ev["deadline"] == "Registration closes on January 28th or when capacity is reached."
    assert not parse_event(REAL["stanley"], "u")["members"]


def test_json_ld_fallback():
    ld = '<script type="application/ld+json">{"@type":"Event","name":"X","startDate":"2027-01-16T17:00:00Z","endDate":"2027-01-16T19:00:00Z","location":{"@type":"Place","name":"Hall"}}</script>'
    ev = parse_event(page("X", "soon", ld=ld), "u")
    assert ev["start"] == "2027-01-16T12:00:00-05:00" and ev["location"] == "Hall"
