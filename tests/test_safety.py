"""When things go wrong: a broken site, failed mail, and keeping addresses out of public output."""

import io
import urllib.error

import pytest
from fakes import REAL, page

from jsb_feed import mail as mail_module
from jsb_feed.web import SiteProblem


@pytest.mark.parametrize("breakage", ["empty", "redesign", "shrunk", "down"])
def test_broken_site_keeps_old_feeds(world, breakage):
    world.day()
    before = {f: f.read_bytes() for f in world.root.rglob("*") if f.is_file()}
    if breakage == "empty":
        world.site.pages = {}
    if breakage == "redesign":
        world.site.pages = {s: "<html><body><h1>New look</h1></body></html>" for s in REAL}
    if breakage == "shrunk":
        world.site.pages = {"stanley": REAL["stanley"]}
    if breakage == "down":

        def site(url):
            raise SiteProblem("down")

        world.site = site
    assert world.day(1) == [] and world.code == 1
    assert before == {f: f.read_bytes() for f in world.root.rglob("*") if f.is_file()}


def test_one_bad_page_is_reported_once(world):
    world.day()
    world.site.pages["odd"] = "<h1>Odd</h1>"
    (mail,) = world.day(1)
    assert "could not be read" in mail[0] and world.day(2) == []


def test_email_failure_retries(world):
    world.day()
    world.broken = True
    world.site.pages["talk"] = page("Talk", "Mar 20, 2027, 6:00 PM – 7:00 PM")
    assert world.day(1) == [] and world.code == 2 and "Talk" in world.ics("partners")
    world.broken = False
    assert world.day(2)[0][0] == "JSB: 1 new event"


def test_dry_run_writes_nothing(world):
    assert world.day(dry_run=True) == [] and list(world.root.iterdir()) == []


def test_no_email_address_in_output(world):
    world.day()
    assert b"me@example.org" not in b"".join(
        f.read_bytes() for f in world.root.rglob("*") if f.is_file()
    )


def test_resend_errors_hide_addresses(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "x")
    monkeypatch.setenv("EMAIL_TO", "me@example.org")

    def refuse(*a, **k):
        raise urllib.error.HTTPError(
            "u",
            403,
            "no",
            {},
            io.BytesIO(b'{"message":"only to your own address (real@example.org)."}'),
        )

    monkeypatch.setattr(mail_module.urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError) as err:
        mail_module.send_email("s", "b")
    assert "403" in str(err.value) and "@" not in str(err.value)
