"""What an event is: its times, which feed it belongs in, and how it reads.

Events are plain dicts.
"""

import re
from datetime import datetime, timedelta

from jsb_feed.config import BANNER_MAX, DEFAULT_HOURS, SESSIONS_MAX, SINGLE_MAX, TZ

CANCELLED = re.compile(
    r"^\W*(?:event )?cancell?ed\b|\(cancell?ed\)|event (?:is|has been) cancell?ed", re.IGNORECASE
)


def start_of(ev) -> datetime:
    """Start time, in Boston time."""
    return datetime.fromisoformat(ev["start"]).astimezone(TZ)


def end_of(ev) -> datetime:
    """End time, in Boston time. Assumes DEFAULT_HOURS when the site lists none."""
    if ev["end"]:
        return datetime.fromisoformat(ev["end"]).astimezone(TZ)
    return start_of(ev) + timedelta(hours=DEFAULT_HOURS)


def shape(ev) -> str:
    """Sort an event by length: "single", "sessions", "banner" or "run"."""
    start, end = start_of(ev), end_of(ev)
    length = end - start
    if length <= SINGLE_MAX:
        return "single"
    daily = timedelta(hours=end.hour - start.hour, minutes=end.minute - start.minute)
    if length < SESSIONS_MAX and timedelta(0) < daily <= timedelta(hours=12):
        return "sessions"
    return "banner" if length <= BANNER_MAX else "run"


def feed_of(ev) -> str:
    """Name of the feed an event belongs in, a key of FEEDS."""
    kind = shape(ev)
    if kind == "run" or (
        kind == "banner" and ev["host"] == "partners" and end_of(ev) - start_of(ev) >= SESSIONS_MAX
    ):
        return "long-runs"
    return ev["host"]


def wants_email(ev) -> bool:
    """Whether the email covers this event. Long runs are only in their feed."""
    return feed_of(ev) != "long-runs"


def display_title(ev) -> str:
    """The title, marked if the event is cancelled or for members only."""
    prefix = "CANCELLED: " if ev["cancelled"] and not CANCELLED.search(ev["title"]) else ""
    return prefix + ("[Members] " if ev["members"] else "") + ev["title"]


def day(when: datetime) -> str:
    """Format a date like "Sat, Apr 3, 2027"."""
    return f"{when:%a, %b} {when.day}, {when.year}"


def clock(when: datetime) -> str:
    """Format a time like "7:00 PM"."""
    return f"{when:%I:%M %p}".lstrip("0")


def say_when(ev) -> str:
    """Describe the date and time in words, to suit the event's shape."""
    start, end, kind = start_of(ev), end_of(ev), shape(ev)
    if start.time() == datetime.min.time() and (end.hour, end.minute) == (23, 59):
        return day(start) if start.date() == end.date() else f"{day(start)} – {day(end)}"
    if kind == "single":
        return f"{day(start)}, {clock(start)}" + (f" – {clock(end)}" if ev["end"] else "")
    if kind == "sessions":
        return f"{day(start)} – {day(end)}, {clock(start)} – {clock(end)} each day (check times)"
    return f"{day(start)} – {day(end)}"


def dedupe(events: dict) -> list[dict]:
    """Keep the most recently edited page where the site has two for one event."""
    best: dict[tuple, dict] = {}
    for ev in events.values():
        key = (ev["title"].casefold(), ev["start"])
        if key not in best or ev.get("lastmod", "") > best[key].get("lastmod", ""):
            best[key] = ev
    return list(best.values())
