"""The landing page: it must offer each feed, under the file name the pipeline writes."""

import re
from pathlib import Path

from jsb_feed.config import FEEDS

INDEX = Path(__file__).parents[1] / "public" / "index.html"


def test_landing_page_offers_each_feed():
    source = INDEX.read_text(encoding="utf-8")
    assert re.findall(r'data-feed="([^"]+)"', source) == list(FEEDS)


def test_landing_page_title_matches_heading():
    source = INDEX.read_text(encoding="utf-8")
    title, heading = (
        re.search(rf"<{tag}>(.*?)</{tag}>", source, re.DOTALL)[1].split() for tag in ("title", "h1")
    )
    assert title == heading
