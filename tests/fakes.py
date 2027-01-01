"""A stand-in for the live site: fake event pages, the listing, and a callable that serves them."""

from datetime import UTC, datetime

from jsb_feed.config import LISTING_URL, SITE, SITEMAP_URL

NOW = datetime(2026, 12, 30, 17, tzinfo=UTC)
NAV = '<nav><ul><li><a href="https://www.japansocietyboston.org/events">Events</a></li></ul></nav>'


def page(
    title,
    when,
    where="Bow Market, Somerville",
    intro="A long enough introduction to the event for readers.",
    about="",
    register="https://example.org/r",
    image=False,
    ld="",
):
    return f"""<html><head>{ld}<script>var x="Time & Location";</script></head><body>{NAV}<main>
    <section><h1>{title}</h1><div><p>Sat, Jan 16</p><span>|</span><p>Somewhere</p></div><p>{intro}</p>
    <a href="{register}"><span>Register</span></a>{f'<img alt="{title}" src="x">' if image else ""}</section>
    <div><h2>Time &amp; Location</h2><div><p>{when}</p><p>{where}</p></div></div>
    {f"<h2>About the event</h2><div><p>{about}</p></div>" if about else ""}
    <a href="https://www.japansocietyboston.org/events">&lt; Back to Events</a></main><footer><p>© 2026</p></footer></body></html>"""


# Text copied from real pages on 2026-12-30.
REAL = {
    "japanese-new-year-celebration-2027": page(
        "Japanese New Year Celebration 2027", "Jan 16, 2027, 12:00 PM – 4:00 PM", image=True
    ),
    "shinnenkai": page(
        "Connect with JSB! – Shinnenkai 2027",
        "Feb 02, 2027, 6:00 PM – 8:00 PM",
        image=True,
        intro="JSB welcomes all members to join us for a new year social. (Open to JSB Members only)",
        about="Cancellation is permitted prior to January 25th. Registration closes on January 28th or when capacity is reached.",
    ),
    "boston-stationery-festival": page(
        "Boston Stationery Festival", "Oct 09, 2027, 9:00 AM – Oct 10, 2027, 6:00 PM"
    ),
    "yamato": page(
        "YAMATO: The Drummers of Japan", "Feb 12, 2027, 8:00 PM – Feb 13, 2027, 10:00 PM"
    ),
    "joya-e": page("Joya-e (除夜会)", "Dec 31, 2026, 6:00 PM – Jan 01, 2027, 12:30 AM"),
    "stanley": page("Stanley Clarke &amp; Hiromi", "Apr 11, 2027, 5:00 PM"),
    "origami": page("Origami Unfolded", "Dec 09, 2026, 10:00 AM – Sep 17, 2028, 5:00 PM"),
    "culinary": page(
        "Culinary Adventure in Tokyo, Japan", "Jan 17, 2027, 8:00 AM – Jan 24, 2027, 5:00 PM"
    ),
    "old": page("Old thing", "Mar 01, 2026, 5:00 PM"),
}
LISTING = f"""<body>{NAV}<h1>Hosted / Sponsored by JSB</h1><ul>
<li><a href="{SITE}/event-details/shinnenkai">Connect with JSB! – Shinnenkai 2027</a></li>
<li><a href="http://www.japansocietyboston.org/boston-stationery-festival">Boston Stationery Festival</a></li></ul>
<h1>From Our Friends</h1><ul><li><a href="https://x.org">Origami Unfolded</a><a href="https://x.org">Learn More</a></li></ul></body>"""


class Site:
    def __init__(self, pages=REAL):
        self.pages, self.lastmod, self.hidden = dict(pages), "2026-12-16", set()

    def __call__(self, url):
        if url == LISTING_URL:
            return LISTING
        if url == SITEMAP_URL:
            urls = "".join(
                f"<url><loc>{SITE}/event-details/{s}</loc><lastmod>{self.lastmod}</lastmod></url>"
                f"<url><loc>{SITE}/event-details/{s}/form</loc><lastmod>{self.lastmod}</lastmod></url>"
                for s in self.pages
                if s not in self.hidden
            )
            return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return self.pages.get(url.rsplit("/", 1)[1])
