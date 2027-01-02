"""The daily email: deciding what is in it, laying it out, and sending it through Resend."""

import hashlib
import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from jsb_feed.config import (
    DETAILS,
    FEEDS,
    LISTING_URL,
    REMIND_DAYS,
    SITE,
    TITLE_EMOJI,
    TZ,
    USER_AGENT,
    WORKDAY_END,
)
from jsb_feed.events import dedupe, format_title, format_when, get_end, get_start, wants_email


def format_email_when(ev) -> str:
    """Format the day and time, led by a sun (starts in the workday) or a sunset (starts later)."""
    text, start = format_when(ev), get_start(ev)
    if not re.search(r"\d:\d\d [AP]M", text):  # all-day, or a range shown without times
        return text
    return f"{'☀️' if start.hour < WORKDAY_END else '🌇'} {text}"


def format_email_title(title: str) -> str:
    """Add an emoji after the title if it is one of the recurring clubs."""
    return title + "".join(
        f" {emoji}"
        for pattern, emoji in TITLE_EMOJI.items()
        if re.search(pattern, title, re.IGNORECASE)
    )


def build_map_url(location: str) -> str | None:
    """Build a Google Maps search for an address or "venue, town"; None for "Online" or "Japan"."""
    if "," not in location or re.match(r"online\b", location, re.IGNORECASE):
        return None
    return "https://www.google.com/maps/search/?" + urllib.parse.urlencode(
        {"api": 1, "query": location}
    )


def format_count(n: int, word: str) -> str:
    """Format a number and its noun, like "1 change" or "2 changes"."""
    return f"{n} {word}" + ("" if n == 1 else "s")


def compose(state: dict, now: datetime) -> tuple[str, str] | None:
    """Build the day's email.

    Returns:
        The subject and the HTML body, or None if there is nothing to say.
    """
    today = now.astimezone(TZ).date()
    live = [e for e in dedupe(state["events"]) if wants_email(e) and get_end(e) > now]
    live.sort(key=lambda e: e["start"])
    active = [e for e in live if not e["cancelled"]]
    new = [e for e in active if not e["announced"]]
    due = [
        e
        for e in active
        if e["announced"]
        and not e["reminded"]
        and 0 < (get_start(e).date() - today).days <= REMIND_DAYS
    ]
    changed = [e for e in live if e["changes"]]
    unreadable = [s for s, u in state["unreadable"].items() if not u["reported"]]
    welcome = not state["welcomed"]

    body, subject = [], []
    if welcome:
        subject.append(f"feed is running, {format_count(len(active), 'upcoming event')}")
        body.append(("Everything coming up", active, None))
    if new:
        subject.append(format_count(len(new), "new event"))
        body.append(("New", new, None))
    if due:
        subject.append(format_count(len(due), "sign-up reminder"))
        body.append(("About a month away: time to sign up", due, None))
    if changed:
        subject.append(format_count(len(changed), "change"))
        body.append(("Changed", changed, "changes"))
    if not (body or state["removed"] or unreadable):
        return None

    e = html.escape
    out = [
        '<div style="font:15px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;'
        'color:#222;max-width:600px">'
    ]
    for heading, items, extra in body:
        out.append(f'<h2 style="font-size:17px;margin:24px 0 8px">{e(heading)}</h2>')
        groups: dict[tuple[str, str], list[dict]] = {}
        # JSB first, each still by date
        for ev in sorted(items, key=lambda ev: ev["host"] != "jsb"):
            groups.setdefault((ev["host"], format_title(ev)), []).append(ev)
        section = None
        for (host, title), dates in groups.items():
            if host != section:
                section = host
                out.append(
                    '<h3 style="font-size:14px;color:#555;border-bottom:1px solid #ddd;'
                    f'margin:20px 0 10px;padding-bottom:4px">{e(FEEDS[host][0])}</h3>'
                )
            ev = dates[0]
            out.append(
                f'<p style="margin:0 0 16px"><a href="{e(ev["url"], True)}" '
                f'style="color:#b3141c;font-weight:600;text-decoration:none">{e(format_email_title(title))}</a><br>'
            )
            out.append("<br>".join(e(format_email_when(d)) for d in dates))
            if ev["location"]:
                link = build_map_url(ev["location"])
                out.append(
                    f"<br>{e(ev['location'])}"
                    + (f' - <a href="{e(link, True)}">Google Maps</a>' if link else "")
                )
            if extra:
                out += [f"<br><b>{e(c)}</b>" for d in dates for c in d["changes"]]
            if ev["deadline"]:
                out.append(f"<br><b>{e(ev['deadline'])}</b>")
            if ev["register"] and not ev["cancelled"]:
                out.append(f'<br><a href="{e(ev["register"], True)}">Register / tickets</a>')
            out.append("</p>")
    if state["removed"]:
        subject.append(f"{len(state['removed'])} removed")
        out.append(
            '<h2 style="font-size:17px;margin:24px 0 8px">'
            "Taken off the site (possibly cancelled)</h2>"
        )
        out += [f"<p>{e(r['title'])}<br>{e(r['when'])}</p>" for r in state["removed"]]
    if unreadable:
        subject = subject or [f"{format_count(len(unreadable), 'page')} could not be read"]
        out.append(
            '<h2 style="font-size:17px;margin:24px 0 8px">Pages the feed could not read</h2>'
        )
        out += [f'<p><a href="{SITE}{DETAILS}{e(s, True)}">{e(s)}</a></p>' for s in unreadable]
    out.append(
        f'<p style="color:#777;font-size:13px">Unofficial feed of <a href="{LISTING_URL}">'
        "japansocietyboston.org/events</a>.</p></div>"
    )
    return "JSB: " + ", ".join(subject), "\n".join(out)


def send_email(subject: str, body: str) -> None:
    """Send through Resend, to the address in EMAIL_TO.

    Raises:
        RuntimeError: Resend refused the email. Any address in its reply is masked.
    """
    payload = {
        "from": os.environ.get("EMAIL_FROM") or "JSB events <onboarding@resend.dev>",
        "to": [os.environ["EMAIL_TO"]],
        "subject": subject,
        "html": body,
    }
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {os.environ['RESEND_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "Idempotency-Key": hashlib.sha256(data).hexdigest(),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        detail = re.sub(r"[^\s\"'(<]+@[^\s\"')>]+", "[address]", detail)  # run logs are public
        raise RuntimeError(f"Resend returned {err.code}: {detail}") from err
