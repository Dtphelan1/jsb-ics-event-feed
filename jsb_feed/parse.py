"""Reading the site's pages: event pages, the sitemap and the /events listing.

No network, no state.
"""

import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import override

from jsb_feed.config import DETAILS, SITE, TZ
from jsb_feed.events import CANCELLED
from jsb_feed.web import SiteProblem

BLOCK_TAGS = {
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "ul",
    "ol",
    "div",
    "section",
    "article",
    "header",
    "footer",
    "main",
    "nav",
    "button",
    "br",
    "figure",
    "table",
    "tr",
    "td",
}
SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}


def clean(text: str) -> str:
    """Collapse every run of whitespace, including the invisible kinds, to one space."""
    return re.sub(r"[\s\u00a0\u202f\u2009\u200b]+", " ", text).strip()


class Page(HTMLParser):
    """Flatten HTML to a list of text blocks, links (with position) and JSON-LD.

    Attributes:
        blocks: (tag, text) for each block of text, in page order.
        links: (position, text, address) for each link, where position counts the blocks before it.
        image_alts: The alternative text of every image.
        json_ld: The source of each JSON-LD script.
    """

    def __init__(self, source: str):
        """Parse the whole of source straight away."""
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

    @override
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

    @override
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

    @override
    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
        elif not self._skip:
            self._buf.append(data)
            if self._href is not None:
                self._link_text.append(data)


# --------------------------------------------------------------------- dates

_DATE = r"(?:[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4})"
_TIME = r"(?:\d{1,2}:\d{2} ?[AaPp]\.?[Mm]\.?)"
_ZONE = r"(?: (?P<{}>[A-Z]{{2,4}}(?:[+-]\d{{1,2}}(?::\d{{2}})?)?))?"
WHEN = re.compile(
    rf"(?P<d1>{_DATE})(?:,? (?:at )?(?P<t1>{_TIME}){_ZONE.format('z1')})?"
    rf"(?: ?[–—-] ?(?:(?P<d2>{_DATE})(?:,? )?)?(?P<t2>{_TIME})?{_ZONE.format('z2')})?"
)
EASTERN = {None, "EST", "EDT", "ET"}


def _parse_moment(day: str, clock: str, zone: str | None) -> datetime:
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
    """Parse the site's 'Time & Location' line.

    Returns:
        The start, and the end if one is listed. None if the text holds no date.

    Raises:
        ValueError: The time zone is unknown, or the end is not after the start.
    """
    m = WHEN.search(clean(text))
    if not m:
        return None
    if not m["t1"]:  # date only: treat as all day
        start = _parse_moment(m["d1"], "12:00 AM", None)
        return start, _parse_moment(m["d2"] or m["d1"], "11:59 PM", None)
    start = _parse_moment(m["d1"], m["t1"], m["z1"] or m["z2"])
    if not m["t2"]:
        return start, None
    end = _parse_moment(m["d2"] or m["d1"], m["t2"], m["z2"] or m["z1"])
    if end <= start and not m["d2"]:
        end += timedelta(days=1)
    if end <= start:
        raise ValueError(f"end is not after start: {text!r}")
    return start, end


def _parse_iso(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.astimezone(TZ) if parsed.tzinfo else parsed.replace(tzinfo=TZ)


# --------------------------------------------------------------- event pages

BUTTONS = re.compile(
    r"^(register( now)?|rsvp|buy tickets?|get tickets?|learn more|read more|details|"
    r"see other events|join|tickets?|share|show map|view map|last available date|\|)$",
    re.IGNORECASE,
)
MEMBERS = re.compile(
    r"members[- ]only\b|open to (?:current )?(?:JSB )?members only"
    r"|limited to Japan Society of Boston members",
    re.IGNORECASE,
)
DEADLINE = re.compile(
    r"[^.!?]*\b(?:registration (?:closes|deadline|ends)|(?:register|rsvp|sign up|apply) by"
    r"|deadline to (?:register|apply|sign up)|application deadline)\b[^.!?]*[.!?]?",
    re.IGNORECASE,
)
TBD = re.compile(r"\b(?:date|time)\b.*\bTBD\b|\bTBD\b.*\b(?:date|time)\b|^TBD$", re.IGNORECASE)


def parse_json_ld(page: Page) -> dict | None:
    """Find the page's structured data for an event, or None if it has none."""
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


def parse_event(source: str, url: str) -> dict:
    """Parse one event page.

    Returns:
        The event. Its start is None if the page says the date is still to be decided.

    Raises:
        ValueError: The page has no title or no usable date.
    """
    page = Page(source)
    heading = next((i for i, (tag, _) in enumerate(page.blocks) if tag == "h1"), None)
    where = next(
        (
            i
            for i, (_, t) in enumerate(page.blocks)
            if re.fullmatch(r"time (?:&|and) location", t, re.IGNORECASE)
        ),
        None,
    )
    ld = parse_json_ld(page) or {}
    title = (
        page.blocks[heading][1]
        if heading is not None
        else clean(html.unescape(str(ld.get("name") or "")))
    )
    if not title:
        raise ValueError("no title found")

    when, location, intro, about, tbd = None, "", "", "", False
    if where is not None:
        section, tail = [], []
        target = section
        for _, text in page.blocks[where + 1 :]:
            if text.startswith(("< Back", "©")) or text == "Share this event":
                break
            if re.fullmatch(r"about the event", text, re.IGNORECASE):
                target = tail
                continue
            target.append(text)
        for i, text in enumerate(section[:4]):
            when = parse_when(text)
            if when:
                location = next((t for t in section[i + 1 :] if not BUTTONS.match(t)), "")
                break
        tbd = when is None and any(TBD.search(t) for t in section[:3])
        about = "\n".join(tail)
        if heading is not None and heading < where:
            candidates = [t for _, t in page.blocks[heading + 1 : where] if not BUTTONS.match(t)]
            intro = max(candidates, key=len, default="")
            if len(intro) < 40:  # only the short date and venue lines
                intro = ""
    if when is None and _parse_iso(ld.get("startDate")):
        when = _parse_iso(ld["startDate"]), _parse_iso(ld.get("endDate"))
        place = ld.get("location") or {}
        if isinstance(place, dict):
            address = place.get("address")
            if isinstance(address, dict):
                address = address.get("streetAddress")
            location = location or clean(
                ", ".join(str(p) for p in (place.get("name"), address) if p)
            )
    if when is None and not tbd:
        raise ValueError("no date found")

    register = ""
    for position, text, href in page.links:
        if (
            heading is not None
            and position > heading
            and href.startswith(("http://", "https://"))
            and (where is None or position <= where)
            and DETAILS not in href
        ):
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
        "cancelled": bool(
            CANCELLED.search(title) or "EventCancelled" in str(ld.get("eventStatus"))
        ),
        "has_image": title in page.image_alts,
    }


# --------------------------------------------------------------- index pages


def parse_sitemap(source: str) -> dict[str, dict]:
    """Parse the sitemap, merging the '/form' twin that Wix lists for some events.

    Returns:
        A dict of lastmod and has_image for each event page, by slug.

    Raises:
        SiteProblem: The sitemap is not valid XML.
    """
    out: dict[str, dict] = {}
    try:
        root = ET.fromstring(source.encode("utf-8"))  # noqa: S314 - JSB's own sitemap, over https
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
    """Find the slugs and titles in the 'Hosted / Sponsored by JSB' section of /events."""
    page = Page(source or "")
    first = next(
        (i for i, (_, t) in enumerate(page.blocks) if t.startswith("Hosted / Sponsored")), None
    )
    last = next(
        (i for i, (_, t) in enumerate(page.blocks) if t.startswith("From Our Friends")), None
    )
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
