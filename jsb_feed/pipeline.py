"""One whole run: load state, read the site, write the feeds, send the email, save state."""

import json
import os
from datetime import datetime
from pathlib import Path

from .config import FEEDS, FETCH_DELAY
from .events import dedupe, display_title, feed_of, say_when
from .ics import build_ics
from .mail import compose, send_email
from .tracker import mark_sent, update
from .web import SiteProblem, fetch


def cell(text: str) -> str:
    return text.replace("|", "\\|")


def report(state: dict) -> str:
    """Markdown table of every event, for the run log."""
    rows = ["| Feed | When | Event | Where | Sign-up note |", "|---|---|---|---|---|"]
    for ev in sorted(dedupe(state["events"]), key=lambda e: e["start"]):
        rows.append(
            f"| {feed_of(ev)} | {cell(say_when(ev))} | [{cell(display_title(ev))}]({ev['url']}) "
            f"| {cell(ev['location'])} | {cell(ev['deadline'])} |"
        )
    for slug, item in state["unreadable"].items():
        rows.append(f"| **not read** | | {slug} | | {cell(item['error'])} |")
    return "\n".join(rows)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="")
    temp.replace(path)


def run(root: Path, now: datetime, dry_run=False, get=fetch, send=send_email, delay=FETCH_DELAY) -> int:
    """Returns the exit code: 0 fine, 1 site problem and nothing written, 2 feeds updated but email failed."""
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
        except Exception as err:  # keep the feed update; retry the email next run
            print(f"::error::Email failed and will be retried next run: {err}")
            status = 2
    write_atomic(state_file, json.dumps(state, ensure_ascii=False, indent=1) + "\n")
    return status
