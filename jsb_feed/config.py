"""Site addresses, thresholds and feed names. Everything meant to be tuned is here."""
from datetime import timedelta
from zoneinfo import ZoneInfo

SITE = "https://www.japansocietyboston.org"
SITEMAP_URL = f"{SITE}/event-pages-sitemap.xml"
LISTING_URL = f"{SITE}/events"
DETAILS = "/event-details/"
TZ = ZoneInfo("America/New_York")
USER_AGENT = "jsb-events-feed/1.0 (unofficial calendar feed; runs once a day)"

REMIND_DAYS = 30                    # sign-up reminder lead time
WORKDAY_END = 16                    # hour; the email marks earlier starts with a sun, the rest with a sunset
DEFAULT_HOURS = 2                   # length assumed when the site lists no end time
SINGLE_MAX = timedelta(hours=16)    # up to this long, it is one event
SESSIONS_MAX = timedelta(days=4)    # up to this long, a range means one session per day
BANNER_MAX = timedelta(days=14)     # up to this long, show an all-day banner
FIRST_RUN_LOOKBACK = 400            # days; older pages are ignored on the first run
FETCH_DELAY = 1.0                   # seconds between page requests

TITLE_EMOJI = {                     # added after matching titles in the email
    r"\bbook club\b": "📖",
    r"\b(?:film|movie) club\b": "🎬",
}

FEEDS = {
    "jsb": ("JSB events", "Hosted or sponsored by the Japan Society of Boston"),
    "partners": ("JSB partner events", "Listed under 'From Our Friends'"),
    "long-runs": ("JSB exhibitions and long runs", "Opening day and closing week"),
}
