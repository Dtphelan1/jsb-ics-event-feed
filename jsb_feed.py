#!/usr/bin/env python3
"""Turn the Japan Society of Boston events pages into calendar feeds plus a daily email.

Standard library only. Usage:
    python jsb_feed.py            normal run: update state/ and public/, send email
    python jsb_feed.py --dry-run  read the site and print what was parsed; write and send nothing
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

SITE = "https://www.japansocietyboston.org"
SITEMAP_URL = f"{SITE}/event-pages-sitemap.xml"
LISTING_URL = f"{SITE}/events"
DETAILS = "/event-details/"
TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent
USER_AGENT = "jsb-events-feed/1.0 (unofficial calendar feed; runs once a day)"

REMIND_DAYS = 30            # sign-up reminder lead time
DEFAULT_HOURS = 2           # length assumed when the site lists no end time
SINGLE_MAX = timedelta(hours=16)    # up to this long, it is one event
SESSIONS_MAX = timedelta(days=4)    # up to this long, a range means one session per day
BANNER_MAX = timedelta(days=14)     # up to this long, show an all-day banner
FIRST_RUN_LOOKBACK = 400    # days; older pages are ignored on the first run
FETCH_DELAY = 1.0           # seconds between page requests

FEEDS = {
    "jsb": ("JSB events", "Hosted or sponsored by the Japan Society of Boston"),
    "partners": ("JSB partner events", "Listed under 'From Our Friends'"),
    "long-runs": ("JSB exhibitions and long runs", "Opening day and closing week"),
}


class SiteProblem(Exception):
    """The site looks wrong. Abort without touching existing output."""


# ------------------------------------------------------------------ fetching

def fetch(url: str, tries: int = 3) -> str | None:
    """Return page text, or None if the page is gone (404/410)."""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                return None
            problem = err
        except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
            problem = err
        if attempt < tries - 1:
            time.sleep(5 * (attempt + 1))
    raise SiteProblem(f"could not fetch {url}: {problem}")


# ------------------------------------------------------------------- parsing

BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "div", "section",
              "article", "header", "footer", "main", "nav", "button", "br", "figure", "table",
              "tr", "td"}
SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}


def clean(text: str) -> str:
    return re.sub(r"[\s\u00a0\u202f\u2009\u200b]+", " ", text).strip()


class Page(HTMLParser):
    """Flatten HTML to a list of text blocks, links (with position) and JSON-LD."""

    def __init__(self, source: str):
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self.links: list[tuple[int, str, str]] = []
        self.image_alts: set[str] = set()
        self.json_ld: list[str] = []
        self._buf, self._tag = [], ""
        self._skip = 0
        self._ld: list[str] | None = None
        self._href, self._link_text = None, []
        self.feed(source)
        self.close()
        self._flush()

    def _flush(self):
        text = clean("".join(self._buf))
        if text:
            self.blocks.append((self._tag, text))
        self._buf = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self._ld = []
        if tag in SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in BLOCK_TAGS:
            self._flush()
            self._tag = tag
        if tag == "a":
            self._href, self._link_text = attrs.get("href") or "", []
        if tag == "img" and attrs.get("alt"):
            self.image_alts.add(clean(attrs["alt"]))

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            if tag == "script" and self._ld is not None:
                self.json_ld.append("".join(self._ld))
                self._ld = None
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag == "a" and self._href is not None:
            self.links.append((len(self.blocks), clean("".join(self._link_text)), self._href))
            self._href = None
        if tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
        elif not self._skip:
            self._buf.append(data)
            if self._href is not None:
                self._link_text.append(data)


_DATE = r"(?:[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4})"
_TIME = r"(?:\d{1,2}:\d{2} ?[AaPp]\.?[Mm]\.?)"
_ZONE = r"(?: (?P<{}>[A-Z]{{2,4}}(?:[+-]\d{{1,2}}(?::\d{{2}})?)?))?"
WHEN = re.compile(
    rf"(?P<d1>{_DATE})(?:,? (?:at )?(?P<t1>{_TIME}){_ZONE.format('z1')})?"
    rf"(?: ?[–—-] ?(?:(?P<d2>{_DATE})(?:,? )?)?(?P<t2>{_TIME})?{_ZONE.format('z2')})?")
EASTERN = {None, "EST", "EDT", "ET"}


def _moment(day: str, clock: str, zone: str | None) -> datetime:
    month, rest = day.split(" ", 1)
    day_part = datetime.strptime(f"{month[:3]} {rest}", "%b %d, %Y")
    parsed = datetime.strptime(re.sub(r"[ .]", "", clock).upper(), "%I:%M%p")
    naive = day_part.replace(hour=parsed.hour, minute=parsed.minute)
    if zone in EASTERN:
        return naive.replace(tzinfo=TZ)
    if zone == "JST":
        return naive.replace(tzinfo=timezone(timedelta(hours=9)))
    offset = re.fullmatch(r"(?:GMT|UTC)(?:([+-])(\d{1,2})(?::(\d{2}))?)?", zone)
    if not offset:
        raise ValueError(f"unknown time zone {zone!r}")
    sign, hours, minutes = offset.groups()
    delta = timedelta(hours=int(hours or 0), minutes=int(minutes or 0))
    return naive.replace(tzinfo=timezone(-delta if sign == "-" else delta))


def parse_when(text: str) -> tuple[datetime, datetime | None] | None:
    """Parse the site's 'Time & Location' line. Returns (start, end or None)."""
    m = WHEN.search(clean(text))
    if not m:
        return None
    if not m["t1"]:     # date only: treat as all day
        start = _moment(m["d1"], "12:00 AM", None)
        return start, _moment(m["d2"] or m["d1"], "11:59 PM", None)
    start = _moment(m["d1"], m["t1"], m["z1"] or m["z2"])
    if not m["t2"]:
        return start, None
    end = _moment(m["d2"] or m["d1"], m["t2"], m["z2"] or m["z1"])
    if end <= start and not m["d2"]:
        end += timedelta(days=1)
    if end <= start:
        raise ValueError(f"end is not after start: {text!r}")
    return start, end


def parse_json_ld(page: Page) -> dict | None:
    for raw in page.json_ld:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and "Event" in str(item.get("@type")):
                return item
    return None


def _iso(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(TZ) if parsed.tzinfo else parsed.replace(tzinfo=TZ)


BUTTONS = re.compile(r"^(register( now)?|rsvp|buy tickets?|get tickets?|learn more|read more|details|"
                     r"see other events|join|tickets?|share|show map|view map|last available date|\|)$", re.I)
MEMBERS = re.compile(r"members[- ]only\b|open to (?:current )?(?:JSB )?members only"
                     r"|limited to Japan Society of Boston members", re.I)
DEADLINE = re.compile(r"[^.!?]*\b(?:registration (?:closes|deadline|ends)|(?:register|rsvp|sign up|apply) by"
                      r"|deadline to (?:register|apply|sign up)|application deadline)\b[^.!?]*[.!?]?", re.I)
CANCELLED = re.compile(r"^\W*(?:event )?cancell?ed\b|\(cancell?ed\)|event (?:is|has been) cancell?ed", re.I)
TBD = re.compile(r"\b(?:date|time)\b.*\bTBD\b|\bTBD\b.*\b(?:date|time)\b|^TBD$", re.I)


def parse_event(source: str, url: str) -> dict:
    """Parse one event page. Raises ValueError if no usable date is found."""
    page = Page(source)
    heading = next((i for i, (tag, _) in enumerate(page.blocks) if tag == "h1"), None)
    where = next((i for i, (_, t) in enumerate(page.blocks)
                  if re.fullmatch(r"time (?:&|and) location", t, re.I)), None)
    ld = parse_json_ld(page) or {}
    title = page.blocks[heading][1] if heading is not None else clean(html.unescape(str(ld.get("name") or "")))
    if not title:
        raise ValueError("no title found")

    when, location, intro, about, tbd = None, "", "", "", False
    if where is not None:
        section, tail = [], []
        target = section
        for _, text in page.blocks[where + 1:]:
            if text.startswith("< Back") or text.startswith("©") or text == "Share this event":
                break
            if re.fullmatch(r"about the event", text, re.I):
                target = tail
                continue
            target.append(text)
        for i, text in enumerate(section[:4]):
            when = parse_when(text)
            if when:
                location = next((t for t in section[i + 1:] if not BUTTONS.match(t)), "")
                break
        tbd = when is None and any(TBD.search(t) for t in section[:3])
        about = "\n".join(tail)
        if heading is not None and heading < where:
            candidates = [t for _, t in page.blocks[heading + 1:where] if not BUTTONS.match(t)]
            intro = max(candidates, key=len, default="")
            if len(intro) < 40:     # only the short date and venue lines
                intro = ""
    if when is None and _iso(ld.get("startDate")):
        when = _iso(ld["startDate"]), _iso(ld.get("endDate"))
        place = ld.get("location") or {}
        if isinstance(place, dict):
            address = place.get("address")
            if isinstance(address, dict):
                address = address.get("streetAddress")
            location = location or clean(", ".join(str(p) for p in (place.get("name"), address) if p))
    if when is None and not tbd:
        raise ValueError("no date found")

    register = ""
    for position, text, href in page.links:
        if heading is not None and position > heading and href.startswith(("http://", "https://")) \
                and (where is None or position <= where) and DETAILS not in href:
            register = href
            break
    deadline = DEADLINE.search(f"{intro}\n{about}".replace("\n", " \n"))
    return {
        "url": url,
        "title": title,
        "start": when[0].isoformat() if when else None,
        "end": when[1].isoformat() if when and when[1] else None,
        "location": location,
        "intro": intro or about.split("\n")[0][:500],
        "register": register,
        "deadline": clean(deadline.group(0)) if deadline else "",
        "members": bool(MEMBERS.search(f"{intro} {about}")),
        "cancelled": bool(CANCELLED.search(title) or "EventCancelled" in str(ld.get("eventStatus"))),
        "has_image": title in page.image_alts,
    }


def parse_sitemap(source: str) -> dict[str, dict]:
    """slug -> {lastmod, has_image}. Merges the '/form' twin that Wix lists for some events."""
    out: dict[str, dict] = {}
    try:
        root = ET.fromstring(source.encode("utf-8"))
    except ET.ParseError as err:
        raise SiteProblem(f"sitemap is not valid XML: {err}") from err
    for node in root.findall("{*}url"):
        loc = (node.findtext("{*}loc") or "").strip()
        if not loc.startswith(SITE) or DETAILS not in loc:
            continue
        slug = loc.split(DETAILS, 1)[1].strip("/").removesuffix("/form")
        entry = out.setdefault(slug, {"lastmod": "", "has_image": False})
        entry["lastmod"] = max(entry["lastmod"], (node.findtext("{*}lastmod") or "")[:10])
        entry["has_image"] |= node.find("{*}image") is not None
    return out


def parse_listing(source: str | None) -> tuple[set[str], set[str]]:
    """Slugs and titles in the 'Hosted / Sponsored by JSB' section of /events."""
    page = Page(source or "")
    first = next((i for i, (_, t) in enumerate(page.blocks) if t.startswith("Hosted / Sponsored")), None)
    last = next((i for i, (_, t) in enumerate(page.blocks) if t.startswith("From Our Friends")), None)
    if first is None or last is None or last < first:
        return set(), set()
    slugs, titles = set(), set()
    for position, text, href in page.links:
        if first <= position < last:
            if DETAILS in href:
                slugs.add(href.split(DETAILS, 1)[1].split("?")[0].strip("/"))
            if text and not BUTTONS.match(text):
                titles.add(text)
    return slugs, titles


# -------------------------------------------------------------- event helpers

def start_of(ev) -> datetime:
    return datetime.fromisoformat(ev["start"]).astimezone(TZ)


def end_of(ev) -> datetime:
    if ev["end"]:
        return datetime.fromisoformat(ev["end"]).astimezone(TZ)
    return start_of(ev) + timedelta(hours=DEFAULT_HOURS)


def shape(ev) -> str:
    """single | sessions | banner | run"""
    start, end = start_of(ev), end_of(ev)
    length = end - start
    if length <= SINGLE_MAX:
        return "single"
    daily = timedelta(hours=end.hour - start.hour, minutes=end.minute - start.minute)
    if length < SESSIONS_MAX and timedelta(0) < daily <= timedelta(hours=12):
        return "sessions"
    return "banner" if length <= BANNER_MAX else "run"


def feed_of(ev) -> str:
    kind = shape(ev)
    if kind == "run" or (kind == "banner" and ev["host"] == "partners" and end_of(ev) - start_of(ev) >= SESSIONS_MAX):
        return "long-runs"
    return ev["host"]


def wants_email(ev) -> bool:
    return feed_of(ev) != "long-runs"


def display_title(ev) -> str:
    prefix = "CANCELLED: " if ev["cancelled"] and not CANCELLED.search(ev["title"]) else ""
    return prefix + ("[Members] " if ev["members"] else "") + ev["title"]


def say_when(ev) -> str:
    start, end = start_of(ev), end_of(ev)
    day = lambda d: f"{d:%a, %b} {d.day}, {d.year}"
    clock = lambda d: f"{d:%I:%M %p}".lstrip("0")
    kind = shape(ev)
    if start.time() == datetime.min.time() and (end.hour, end.minute) == (23, 59):
        return day(start) if start.date() == end.date() else f"{day(start)} – {day(end)}"
    if kind == "single":
        return f"{day(start)}, {clock(start)}" + (f" – {clock(end)}" if ev["end"] else "")
    if kind == "sessions":
        return f"{day(start)} – {day(end)}, {clock(start)} – {clock(end)} each day (check times)"
    return f"{day(start)} – {day(end)}"


# ----------------------------------------------------------------------- ICS

def ics_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r", "").replace("\n", "\\n"))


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
    return "\r\n".join(out + [current])


def calendar_entries(ev) -> list[dict]:
    """Expand an event to calendar entries: dicts of suffix, title, start, end (date or datetime)."""
    start, end, title, kind = start_of(ev), end_of(ev), display_title(ev), shape(ev)
    all_day = start.time() == datetime.min.time() and (end.hour, end.minute) == (23, 59)
    one = timedelta(days=1)
    if kind == "single" and not all_day:
        return [dict(suffix="", title=title, start=start, end=end)]
    if kind == "sessions":
        days = (end.date() - start.date()).days + 1
        return [dict(suffix=f"-day{n + 1}", title=f"{title} (day {n + 1} of {days})",
                     start=datetime.combine(start.date() + n * one, start.time(), TZ),
                     end=datetime.combine(start.date() + n * one, end.time(), TZ)) for n in range(days)]
    if kind != "run":
        return [dict(suffix="", title=title, start=start.date(), end=end.date() + one)]
    return [dict(suffix="-opens", title=f"Opens: {title}", start=start.date(), end=start.date() + one),
            dict(suffix="-closing", title=f"Last week: {title}",
                 start=end.date() - 6 * one, end=end.date() + one)]


def describe(ev) -> str:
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
    name, about = FEEDS[feed]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//jsb-events-feed//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{ics_escape(name)}",
             f"X-WR-CALDESC:{ics_escape(about + '. Unofficial feed.')}",
             "X-WR-TIMEZONE:America/New_York", "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]
    utc = lambda d: d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for ev in sorted(events, key=lambda e: (e["start"], e["uid"])):
        for entry in calendar_entries(ev):
            whole = not isinstance(entry["start"], datetime)
            stamp = (lambda k, d: f"{k};VALUE=DATE:{d:%Y%m%d}") if whole else (lambda k, d: f"{k}:{utc(d)}")
            lines += ["BEGIN:VEVENT", f"UID:{ev['uid']}{entry['suffix']}@jsb-events-feed",
                      f"DTSTAMP:{utc(datetime.fromisoformat(ev['changed_at']))}", f"SEQUENCE:{ev['sequence']}",
                      stamp("DTSTART", entry["start"]), stamp("DTEND", entry["end"]),
                      f"SUMMARY:{ics_escape(entry['title'])}", f"DESCRIPTION:{ics_escape(describe(ev))}",
                      f"URL:{ev['url']}", f"STATUS:{'CANCELLED' if ev['cancelled'] else 'CONFIRMED'}"]
            if ev["location"]:
                lines.append(f"LOCATION:{ics_escape(ev['location'])}")
            if whole:
                lines.append("TRANSP:TRANSPARENT")
            if wants_email(ev) and not ev["cancelled"] and entry["suffix"] in ("", "-day1"):
                lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:-P{REMIND_DAYS}D",
                          f"DESCRIPTION:{ics_escape('Sign up? ' + ev['title'])}", "END:VALARM"]
            lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


# --------------------------------------------------------------------- update

def merge(old: dict | None, new: dict, now: datetime, first_run: bool) -> dict:
    """Combine a freshly parsed page with what we knew, queueing anything worth emailing."""
    today = now.astimezone(TZ).date()
    days_left = (start_of(new).date() - today).days
    if old is None:
        slug = new["url"].split(DETAILS, 1)[1]
        return {**new, "uid": hashlib.sha1(slug.encode()).hexdigest()[:16], "sequence": 0,
                "changed_at": now.isoformat(), "first_seen": today.isoformat(),
                "announced": first_run, "reminded": days_left <= REMIND_DAYS, "changes": []}
    ev = {**old, **new}
    differs = [k for k in new if new[k] != old.get(k)]
    if not differs:
        return ev
    ev["sequence"], ev["changed_at"] = old["sequence"] + 1, now.isoformat()
    if ev["announced"] and end_of(ev) > now:
        changes = list(old["changes"])
        if new["cancelled"] and not old["cancelled"]:
            changes.append("Cancelled")
        if "start" in differs or "end" in differs:
            changes.append(f"Time: was {say_when(old)}")
        if "location" in differs:
            changes.append(f"Venue: was {old['location'] or 'not listed'}")
        ev["changes"] = changes
    if "start" in differs and days_left > REMIND_DAYS:
        ev["reminded"] = False
    return ev


def update(state: dict, now: datetime, get=fetch, delay: float = FETCH_DELAY, log=print) -> dict:
    """Read the site and return new state. Raises SiteProblem rather than return bad data."""
    today = now.astimezone(TZ).date()
    first_run = not state.get("last_run")
    old_events = state.get("events", {})
    seen = dict(state.get("seen", {}))      # slug -> lastmod for pages needing no refetch
    unreadable = dict(state.get("unreadable", {}))
    source = get(SITEMAP_URL)
    sitemap = parse_sitemap(source) if source else {}
    if not sitemap:
        raise SiteProblem("sitemap lists no event pages")
    if len(sitemap) < state.get("sitemap_size", 0) * 0.5:
        raise SiteProblem(f"sitemap shrank from {state['sitemap_size']} to {len(sitemap)} pages")
    hosted_slugs, hosted_titles = parse_listing(get(LISTING_URL))
    if not hosted_slugs:
        log("warning: could not read the hosted section of /events; using images to tell hosts apart")

    cutoff = (today - timedelta(days=FIRST_RUN_LOOKBACK)).isoformat()
    todo = []
    for slug, info in sitemap.items():
        known = old_events.get(slug)
        if known and end_of(known) > now:
            todo.append(slug)                       # upcoming: recheck daily
        elif known or slug in seen:
            if info["lastmod"] > (seen[slug] if slug in seen else known.get("lastmod", "")):
                todo.append(slug)                   # past, but edited
        elif not info["lastmod"] or info["lastmod"] >= cutoff:
            todo.append(slug)
        else:
            seen[slug] = info["lastmod"]
    missing = [s for s, ev in old_events.items() if s not in sitemap and end_of(ev) > now]

    events, failures, removed, gone = dict(old_events), {}, list(state.get("removed", [])), []
    log(f"{len(sitemap)} event pages listed, checking {len(todo) + len(missing)}")
    for slug in todo + missing:
        url = f"{SITE}{DETAILS}{slug}"
        try:
            source = get(url)
        except SiteProblem as err:
            failures[slug] = str(err)
            continue
        finally:
            time.sleep(delay)
        if source is None:
            if slug in old_events and end_of(old_events[slug]) > now:
                gone.append(slug)
            continue
        info = sitemap.get(slug, {"lastmod": "", "has_image": False})
        try:
            new = parse_event(source, url)
        except ValueError as err:
            failures[slug] = str(err)
            continue
        has_image = new.pop("has_image") or info["has_image"]
        if new["start"] is None:                    # "date TBD": look again tomorrow
            if slug in events:
                failures[slug] = "date changed to TBD"
            else:
                log(f"date TBD: {new['title']}")
            continue
        new["lastmod"] = info["lastmod"]
        hosted = slug in hosted_slugs or new["title"] in hosted_titles or has_image
        new["host"] = "jsb" if hosted else "partners"
        old = old_events.get(slug)
        if old is None and end_of(new) <= now:
            seen[slug] = info["lastmod"]            # already over when first seen
            continue
        # lastmod alone is not a change worth bumping the calendar entry for
        if old:
            old = {**old, "lastmod": new["lastmod"]}
        events[slug] = merge(old, new, now, first_run)

    checked = len(todo) + len(missing)
    if len(failures) > max(2, checked * 0.25):
        sample = "; ".join(f"{s}: {e}" for s, e in list(failures.items())[:3])
        raise SiteProblem(f"{len(failures)} of {checked} pages could not be read ({sample})")
    if len(gone) > max(3, len(old_events) * 0.5):
        raise SiteProblem(f"{len(gone)} upcoming event pages vanished at once")
    if first_run and not events:
        raise SiteProblem("no upcoming events found")

    for slug in gone:
        lost = events.pop(slug)
        twin = next((s for s, e in events.items() if e["title"] == lost["title"] and e["start"] == lost["start"]), None)
        if twin:    # page was renamed: keep its identity and history, say nothing
            keep = ("uid", "first_seen", "announced", "reminded")
            events[twin].update({k: lost[k] for k in keep}, sequence=lost["sequence"] + 1)
        elif wants_email(lost) and lost["announced"]:
            removed.append({"title": display_title(lost), "when": say_when(lost), "url": LISTING_URL})

    kept = {}
    for slug, err in failures.items():
        kept[slug] = unreadable.get(slug) or {"error": err, "reported": False}
        log(f"warning: could not read {slug}: {err}")
    return {"last_run": now.isoformat(timespec="seconds"), "sitemap_size": len(sitemap),
            "welcomed": state.get("welcomed", False), "events": dict(sorted(events.items())),
            "seen": dict(sorted(seen.items())), "removed": removed, "unreadable": kept}


def dedupe(events: dict) -> list[dict]:
    """The site sometimes has two pages for one event. Keep the most recently edited."""
    best: dict[tuple, dict] = {}
    for ev in events.values():
        key = (ev["title"].casefold(), ev["start"])
        if key not in best or ev.get("lastmod", "") > best[key].get("lastmod", ""):
            best[key] = ev
    return list(best.values())


# --------------------------------------------------------------------- email

def compose(state: dict, now: datetime) -> tuple[str, str] | None:
    """Build the day's email as (subject, html), or None if there is nothing to say."""
    today = now.astimezone(TZ).date()
    live = [e for e in dedupe(state["events"]) if wants_email(e) and end_of(e) > now]
    live.sort(key=lambda e: e["start"])
    active = [e for e in live if not e["cancelled"]]
    new = [e for e in active if not e["announced"]]
    due = [e for e in active if e["announced"] and not e["reminded"]
           and 0 < (start_of(e).date() - today).days <= REMIND_DAYS]
    changed = [e for e in live if e["changes"]]
    unreadable = [s for s, u in state["unreadable"].items() if not u["reported"]]
    welcome = not state["welcomed"]
    count = lambda n, word: f"{n} {word}" + ("" if n == 1 else "s")

    body, subject = [], []
    if welcome:
        subject.append(f"feed is running, {count(len(active), 'upcoming event')}")
        body.append(("Everything coming up", active, None))
    if new:
        subject.append(count(len(new), "new event"))
        body.append(("New", new, None))
    if due:
        subject.append(count(len(due), "sign-up reminder"))
        body.append(("About a month away: time to sign up", due, None))
    if changed:
        subject.append(count(len(changed), "change"))
        body.append(("Changed", changed, "changes"))
    if not (body or state["removed"] or unreadable):
        return None

    e = html.escape
    out = ['<div style="font:15px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#222;max-width:600px">']
    for heading, items, extra in body:
        out.append(f'<h2 style="font-size:17px;margin:24px 0 8px">{e(heading)}</h2>')
        groups: dict[str, list[dict]] = {}
        for ev in items:
            groups.setdefault(display_title(ev), []).append(ev)
        for title, dates in groups.items():
            ev = dates[0]
            out.append(f'<p style="margin:0 0 16px"><a href="{e(ev["url"], True)}" '
                       f'style="color:#b3141c;font-weight:600;text-decoration:none">{e(title)}</a><br>')
            out.append("<br>".join(e(say_when(d)) for d in dates))
            if ev["location"]:
                out.append(f"<br>{e(ev['location'])}")
            if extra:
                out += [f"<br><b>{e(c)}</b>" for d in dates for c in d["changes"]]
            if ev["deadline"]:
                out.append(f"<br><b>{e(ev['deadline'])}</b>")
            if ev["register"] and not ev["cancelled"]:
                out.append(f'<br><a href="{e(ev["register"], True)}">Register / tickets</a>')
            out.append("</p>")
    if state["removed"]:
        subject.append(f"{len(state['removed'])} removed")
        out.append('<h2 style="font-size:17px;margin:24px 0 8px">Taken off the site (possibly cancelled)</h2>')
        out += [f"<p>{e(r['title'])}<br>{e(r['when'])}</p>" for r in state["removed"]]
    if unreadable:
        subject = subject or [f"{count(len(unreadable), 'page')} could not be read"]
        out.append('<h2 style="font-size:17px;margin:24px 0 8px">Pages the feed could not read</h2>')
        out += [f'<p><a href="{SITE}{DETAILS}{e(s, True)}">{e(s)}</a></p>' for s in unreadable]
    out.append(f'<p style="color:#777;font-size:13px">Unofficial feed of <a href="{LISTING_URL}">'
               "japansocietyboston.org/events</a>.</p></div>")
    return "JSB: " + ", ".join(subject), "\n".join(out)


def mark_sent(state: dict, now: datetime) -> None:
    today = now.astimezone(TZ).date()
    for ev in state["events"].values():
        ev["announced"], ev["changes"] = True, []
        if (start_of(ev).date() - today).days <= REMIND_DAYS:
            ev["reminded"] = True
    for item in state["unreadable"].values():
        item["reported"] = True
    state["removed"], state["welcomed"] = [], True


def send_email(subject: str, body: str) -> None:
    """Send through Resend. Raises on failure."""
    payload = {"from": os.environ.get("EMAIL_FROM") or "JSB events <onboarding@resend.dev>",
               "to": [os.environ["EMAIL_TO"]], "subject": subject, "html": body}
    data = json.dumps(payload).encode()
    req = urllib.request.Request("https://api.resend.com/emails", data=data, method="POST", headers={
        "Authorization": f"Bearer {os.environ['RESEND_API_KEY']}", "Content-Type": "application/json",
        "User-Agent": USER_AGENT, "Idempotency-Key": hashlib.sha256(data).hexdigest()})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        detail = re.sub(r"[^\s\"'(<]+@[^\s\"')>]+", "[address]", detail)     # run logs are public
        raise RuntimeError(f"Resend returned {err.code}: {detail}") from err


# ---------------------------------------------------------------------- main

def report(state: dict) -> str:
    rows = ["| Feed | When | Event | Where | Sign-up note |", "|---|---|---|---|---|"]
    cell = lambda t: t.replace("|", "\\|")
    for ev in sorted(dedupe(state["events"]), key=lambda e: e["start"]):
        rows.append(f"| {feed_of(ev)} | {cell(say_when(ev))} | [{cell(display_title(ev))}]({ev['url']}) "
                    f"| {cell(ev['location'])} | {cell(ev['deadline'])} |")
    for slug, item in state["unreadable"].items():
        rows.append(f"| **not read** | | {slug} | | {cell(item['error'])} |")
    return "\n".join(rows)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="")
    temp.replace(path)


def run(root: Path, now: datetime, dry_run=False, get=fetch, send=send_email, delay=FETCH_DELAY) -> int:
    state_file = root / "state" / "events.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    try:
        state = update(state, now, get, delay)
    except SiteProblem as err:
        print(f"::error::{err}. Existing feeds were left alone.")
        return 1
    summary = report(state)
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(summary + "\n")
    if dry_run:
        print("Dry run: nothing written or sent.")
        return 0

    for feed in FEEDS:
        chosen = [ev for ev in dedupe(state["events"]) if feed_of(ev) == feed]
        write_atomic(root / "public" / f"{feed}.ics", build_ics(feed, chosen))
    status, message = 0, compose(state, now)
    if message and not (os.environ.get("RESEND_API_KEY") and os.environ.get("EMAIL_TO")):
        print("::warning::Email is not set up (RESEND_API_KEY, EMAIL_TO). Items stay queued.")
    elif message:
        try:
            send(*message)
            print(f"Sent: {message[0]}")
            mark_sent(state, now)
        except Exception as err:    # keep the feed update; retry the email next run
            print(f"::error::Email failed and will be retried next run: {err}")
            status = 2
    write_atomic(state_file, json.dumps(state, ensure_ascii=False, indent=1) + "\n")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print what was parsed; write and send nothing")
    sys.exit(run(ROOT, datetime.now(timezone.utc), parser.parse_args().dry_run))
