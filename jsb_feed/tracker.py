"""Comparing the site with what we knew yesterday. Takes the old state and returns the new one."""

import hashlib
import time
from datetime import datetime, timedelta

from jsb_feed.config import (
    DETAILS,
    FETCH_DELAY,
    FIRST_RUN_LOOKBACK,
    LISTING_URL,
    REMIND_DAYS,
    SITE,
    SITEMAP_URL,
    TZ,
)
from jsb_feed.events import format_title, format_when, get_end, get_start, wants_email
from jsb_feed.parse import parse_event, parse_listing, parse_sitemap
from jsb_feed.web import SiteProblem, fetch


def merge(old: dict | None, new: dict, now: datetime, first_run: bool) -> dict:
    """Combine a freshly parsed page with what we knew, queueing anything worth emailing."""
    today = now.astimezone(TZ).date()
    days_left = (get_start(new).date() - today).days
    if old is None:
        slug = new["url"].split(DETAILS, 1)[1]
        return {
            **new,
            "uid": hashlib.sha1(slug.encode(), usedforsecurity=False).hexdigest()[:16],
            "sequence": 0,
            "changed_at": now.isoformat(),
            "first_seen": today.isoformat(),
            "announced": first_run,
            "reminded": days_left <= REMIND_DAYS,
            "changes": [],
        }
    ev = {**old, **new}
    differs = [k for k in new if new[k] != old.get(k)]
    if not differs:
        return ev
    ev["sequence"], ev["changed_at"] = old["sequence"] + 1, now.isoformat()
    if ev["announced"] and get_end(ev) > now:
        changes = list(old["changes"])
        if new["cancelled"] and not old["cancelled"]:
            changes.append("Cancelled")
        if "start" in differs or "end" in differs:
            changes.append(f"Time: was {format_when(old)}")
        if "location" in differs:
            changes.append(f"Venue: was {old['location'] or 'not listed'}")
        ev["changes"] = changes
    if "start" in differs and days_left > REMIND_DAYS:
        ev["reminded"] = False
    return ev


def update(state: dict, now: datetime, get=fetch, delay: float = FETCH_DELAY, log=print) -> dict:
    """Read the site and work out the new state.

    Args:
        state: The state saved by the last run, or an empty dict on the first.
        now: The current time, in UTC.
        get: Fetches a page. Tests replace it.
        delay: Seconds to wait between pages.
        log: Takes each line for the run log.

    Returns:
        The new state. The old one is left as it was.

    Raises:
        SiteProblem: The site looks broken, so its data should not be used.
    """
    today = now.astimezone(TZ).date()
    first_run = not state.get("last_run")
    old_events = state.get("events", {})
    seen = dict(state.get("seen", {}))  # slug -> lastmod for pages needing no refetch
    unreadable = dict(state.get("unreadable", {}))
    source = get(SITEMAP_URL)
    sitemap = parse_sitemap(source) if source else {}
    if not sitemap:
        raise SiteProblem("sitemap lists no event pages")
    if len(sitemap) < state.get("sitemap_size", 0) * 0.5:
        raise SiteProblem(f"sitemap shrank from {state['sitemap_size']} to {len(sitemap)} pages")
    hosted_slugs, hosted_titles = parse_listing(get(LISTING_URL))
    if not hosted_slugs:
        log(
            "warning: could not read the hosted section of /events; "
            "using images to tell hosts apart"
        )

    cutoff = (today - timedelta(days=FIRST_RUN_LOOKBACK)).isoformat()
    todo = []
    for slug, info in sitemap.items():
        known = old_events.get(slug)
        if known and get_end(known) > now:
            todo.append(slug)  # upcoming: recheck daily
        elif known or slug in seen:
            if info["lastmod"] > (seen[slug] if slug in seen else known.get("lastmod", "")):
                todo.append(slug)  # past, but edited
        elif not info["lastmod"] or info["lastmod"] >= cutoff:
            todo.append(slug)
        else:
            seen[slug] = info["lastmod"]
    missing = [s for s, ev in old_events.items() if s not in sitemap and get_end(ev) > now]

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
            if slug in old_events and get_end(old_events[slug]) > now:
                gone.append(slug)
            continue
        info = sitemap.get(slug, {"lastmod": "", "has_image": False})
        try:
            new = parse_event(source, url)
        except ValueError as err:
            failures[slug] = str(err)
            continue
        has_image = new.pop("has_image") or info["has_image"]
        if new["start"] is None:  # "date TBD": look again tomorrow
            if slug in events:
                failures[slug] = "date changed to TBD"
            else:
                log(f"date TBD: {new['title']}")
            continue
        new["lastmod"] = info["lastmod"]
        hosted = slug in hosted_slugs or new["title"] in hosted_titles or has_image
        new["host"] = "jsb" if hosted else "partners"
        old = old_events.get(slug)
        if old is None and get_end(new) <= now:
            seen[slug] = info["lastmod"]  # already over when first seen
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
        twin = next(
            (
                s
                for s, e in events.items()
                if e["title"] == lost["title"] and e["start"] == lost["start"]
            ),
            None,
        )
        if twin:  # page was renamed: keep its identity and history, say nothing
            keep = ("uid", "first_seen", "announced", "reminded")
            events[twin].update({k: lost[k] for k in keep}, sequence=lost["sequence"] + 1)
        elif wants_email(lost) and lost["announced"]:
            removed.append(
                {"title": format_title(lost), "when": format_when(lost), "url": LISTING_URL}
            )

    kept = {}
    for slug, err in failures.items():
        kept[slug] = unreadable.get(slug) or {"error": err, "reported": False}
        log(f"warning: could not read {slug}: {err}")
    return {
        "last_run": now.isoformat(timespec="seconds"),
        "sitemap_size": len(sitemap),
        "welcomed": state.get("welcomed", False),
        "events": dict(sorted(events.items())),
        "seen": dict(sorted(seen.items())),
        "removed": removed,
        "unreadable": kept,
    }


def mark_sent(state: dict, now: datetime) -> None:
    """Clear everything the email just covered, so it is not sent twice."""
    today = now.astimezone(TZ).date()
    for ev in state["events"].values():
        ev["announced"], ev["changes"] = True, []
        if (get_start(ev).date() - today).days <= REMIND_DAYS:
            ev["reminded"] = True
    for item in state["unreadable"].values():
        item["reported"] = True
    state["removed"], state["welcomed"] = [], True
