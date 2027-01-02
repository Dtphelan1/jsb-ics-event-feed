"""What an event is: its times, which feed it belongs in, and how it reads.

Events are plain dicts.
"""

import re
from datetime import datetime, timedelta

from jsb_feed.config import BANNER_MAX, DEFAULT_HOURS, SESSIONS_MAX, SINGLE_MAX, TZ

CANCELLED = re.compile(
    r"^\W*(?:event )?cancell?ed\b|\(cancell?ed\)|event (?:is|has been) cancell?ed", re.IGNORECASE
)


def get_start(ev) -> datetime:
    """Get the start, in Boston time."""
    return datetime.fromisoformat(ev["start"]).astimezone(TZ)


def get_end(ev) -> datetime:
    """Get the end, in Boston time, assuming DEFAULT_HOURS when the site lists none."""
    if ev["end"]:
        return datetime.fromisoformat(ev["end"]).astimezone(TZ)
    return get_start(ev) + timedelta(hours=DEFAULT_HOURS)


def classify_event(ev) -> str:
    """Classify an event by length, as "single", "sessions", "banner" or "run"."""
    start, end = get_start(ev), get_end(ev)
    length = end - start
    if length <= SINGLE_MAX:
        return "single"
    daily = timedelta(hours=end.hour - start.hour, minutes=end.minute - start.minute)
    if length < SESSIONS_MAX and timedelta(0) < daily <= timedelta(hours=12):
        return "sessions"
    return "banner" if length <= BANNER_MAX else "run"


def choose_feed(ev) -> str:
    """Choose the feed an event belongs in, a key of FEEDS."""
    kind = classify_event(ev)
    if kind == "run" or (
        kind == "banner"
        and ev["host"] == "partners"
        and get_end(ev) - get_start(ev) >= SESSIONS_MAX
    ):
        return "long-runs"
    return ev["host"]


def wants_email(ev) -> bool:
    """Whether the email covers this event. Long runs are only in their feed."""
    return choose_feed(ev) != "long-runs"


def format_title(ev) -> str:
    """Format the title, marking events that are cancelled or for members only."""
    prefix = "CANCELLED: " if ev["cancelled"] and not CANCELLED.search(ev["title"]) else ""
    return prefix + ("[Members] " if ev["members"] else "") + ev["title"]


def format_day(when: datetime) -> str:
    """Format a date like "Sat, Apr 3, 2027"."""
    return f"{when:%a, %b} {when.day}, {when.year}"


def format_time(when: datetime) -> str:
    """Format a time like "7:00 PM"."""
    return f"{when:%I:%M %p}".lstrip("0")


def format_when(ev) -> str:
    """Format the date and time in words, to suit the kind of event."""
    start, end, kind = get_start(ev), get_end(ev), classify_event(ev)
    first_day, last_day = format_day(start), format_day(end)
    start_time, end_time = format_time(start), format_time(end)
    if start.time() == datetime.min.time() and (end.hour, end.minute) == (23, 59):
        return first_day if first_day == last_day else f"{first_day} – {last_day}"
    if kind == "single":
        return f"{first_day}, {start_time}" + (f" – {end_time}" if ev["end"] else "")
    if kind == "sessions":
        return f"{first_day} – {last_day}, {start_time} – {end_time} each day (check times)"
    return f"{first_day} – {last_day}"


def dedupe(events: dict) -> list[dict]:
    """Keep the most recently edited page where the site has two for one event."""
    best: dict[tuple, dict] = {}
    for ev in events.values():
        key = (ev["title"].casefold(), ev["start"])
        if key not in best or ev.get("lastmod", "") > best[key].get("lastmod", ""):
            best[key] = ev
    return list(best.values())
