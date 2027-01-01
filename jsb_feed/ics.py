"""Writing iCalendar text by hand."""

from datetime import UTC, datetime, timedelta

from jsb_feed.config import DEFAULT_HOURS, FEEDS, REMIND_DAYS, TZ
from jsb_feed.events import display_title, end_of, say_when, shape, start_of, wants_email


def ics_escape(text: str) -> str:
    """Escape the characters that have a meaning in iCalendar values."""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def fold(line: str) -> str:
    """Fold to 75 octets without splitting a UTF-8 character."""
    out, current, size = [], "", 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > 75:
            out.append(current)
            current, size = " ", 1
        current += ch
        size += width
    return "\r\n".join([*out, current])


def utc(when: datetime) -> str:
    """Format a time as iCalendar UTC, like "20270403T230000Z"."""
    return when.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def calendar_entries(ev) -> list[dict]:
    """Expand an event to the calendar entries that show it.

    Returns:
        Dicts of suffix, title, start and end. Start and end are dates for all-day entries and
        datetimes for the rest. The suffix tells apart entries that share an event's uid.
    """
    start, end, title, kind = start_of(ev), end_of(ev), display_title(ev), shape(ev)
    all_day = start.time() == datetime.min.time() and (end.hour, end.minute) == (23, 59)
    one = timedelta(days=1)
    if kind == "single" and not all_day:
        return [dict(suffix="", title=title, start=start, end=end)]
    if kind == "sessions":
        days = (end.date() - start.date()).days + 1
        return [
            dict(
                suffix=f"-day{n + 1}",
                title=f"{title} (day {n + 1} of {days})",
                start=datetime.combine(start.date() + n * one, start.time(), TZ),
                end=datetime.combine(start.date() + n * one, end.time(), TZ),
            )
            for n in range(days)
        ]
    if kind != "run":
        return [dict(suffix="", title=title, start=start.date(), end=end.date() + one)]
    return [
        dict(suffix="-opens", title=f"Opens: {title}", start=start.date(), end=start.date() + one),
        dict(
            suffix="-closing",
            title=f"Last week: {title}",
            start=end.date() - 6 * one,
            end=end.date() + one,
        ),
    ]


def describe(ev) -> str:
    """Write the description shown when a calendar entry is opened."""
    parts = [ev["intro"]]
    if ev["deadline"]:
        parts.append(f"Sign-up note: {ev['deadline']}")
    if shape(ev) != "single":
        parts.append(f"Listed as: {say_when(ev)}")
    elif not ev["end"]:
        parts.append(f"No end time listed; {DEFAULT_HOURS} hours assumed.")
    if ev["register"]:
        parts.append(f"Register / tickets: {ev['register']}")
    parts.append(f"JSB page: {ev['url']}")
    return "\n\n".join(p for p in parts if p)


def build_ics(feed: str, events: list[dict]) -> str:
    """Write one feed, a key of FEEDS, as the text of an .ics file."""
    name, about = FEEDS[feed]
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//jsb-events-feed//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{ics_escape(name)}",
        f"X-WR-CALDESC:{ics_escape(about + '. Unofficial feed.')}",
        "X-WR-TIMEZONE:America/New_York",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H",
        "X-PUBLISHED-TTL:PT12H",
    ]
    for ev in sorted(events, key=lambda e: (e["start"], e["uid"])):
        for entry in calendar_entries(ev):
            whole = not isinstance(entry["start"], datetime)
            stamp = (
                (lambda k, d: f"{k};VALUE=DATE:{d:%Y%m%d}")
                if whole
                else (lambda k, d: f"{k}:{utc(d)}")
            )
            lines += [
                "BEGIN:VEVENT",
                f"UID:{ev['uid']}{entry['suffix']}@jsb-events-feed",
                f"DTSTAMP:{utc(datetime.fromisoformat(ev['changed_at']))}",
                f"SEQUENCE:{ev['sequence']}",
                stamp("DTSTART", entry["start"]),
                stamp("DTEND", entry["end"]),
                f"SUMMARY:{ics_escape(entry['title'])}",
                f"DESCRIPTION:{ics_escape(describe(ev))}",
                f"URL:{ev['url']}",
                f"STATUS:{'CANCELLED' if ev['cancelled'] else 'CONFIRMED'}",
            ]
            if ev["location"]:
                lines.append(f"LOCATION:{ics_escape(ev['location'])}")
            if whole:
                lines.append("TRANSP:TRANSPARENT")
            if wants_email(ev) and not ev["cancelled"] and entry["suffix"] in ("", "-day1"):
                lines += [
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"TRIGGER:-P{REMIND_DAYS}D",
                    f"DESCRIPTION:{ics_escape('Sign up? ' + ev['title'])}",
                    "END:VALARM",
                ]
            lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"
