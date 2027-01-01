"""Fetching pages, and the error that means the site cannot be trusted today."""

import time
import urllib.error
import urllib.request

from jsb_feed.config import USER_AGENT


class SiteProblem(Exception):
    """The site looks wrong. Abort without touching existing output."""


def fetch(url: str, tries: int = 3) -> str | None:
    """Fetch a page, trying again if the site does not answer.

    Returns:
        The page's text, or None if the page is gone (404 or 410).

    Raises:
        SiteProblem: Every try failed.
    """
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
