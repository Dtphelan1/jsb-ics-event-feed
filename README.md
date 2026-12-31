# JSB events feed

Turns the [Japan Society of Boston events page](https://www.japansocietyboston.org/events) into calendar
feeds, plus one short email on days when something is new, changed, or about a month away. Unofficial.

## Setup

1. **Repo.** Create a public GitHub repo and push these files to `main`.
2. **Pages.** Settings > Pages > Source: **GitHub Actions**.
3. **Check it first.** Actions > Update feeds > Run workflow, leaving "Only show what was read" ticked.
   The run summary shows a table of every event. Compare it with the site.
4. **Email.** Sign up at [resend.com](https://resend.com) with the address that should get the emails
   (its free test sender only delivers to the account owner). Create an API key with sending access.
   In Settings > Secrets and variables > Actions, add `RESEND_API_KEY` and `EMAIL_TO`.
5. **Go live.** Run the workflow again with the box unticked. You get one "feed is running" email.
6. **Subscribe.** Open `https://<user>.github.io/<repo>/` and add the feeds you want.

It then runs every morning. GitHub emails you if a run fails.

## How it behaves

| Situation | Result |
|---|---|
| Up to 16 hours | One entry. With no end time listed, 2 hours is assumed and noted |
| Range under 4 days with daytime hours | One entry per day ("day 1 of 2"). The site gives only the overall range, so check times |
| Other JSB range up to 14 days | One all-day banner in the JSB feed |
| Partner event of 4+ days, or anything over 14 days | `long-runs` feed: a banner up to 14 days, otherwise opening day and last week. No emails |
| New event | Emailed once. If it is under 30 days away, that is also its reminder |
| 30 days before | Sign-up reminder, with any "registration closes..." sentence found on the page |
| Time or venue changes, or cancelled | Calendar updated and emailed |
| Page deleted | Removed from the calendar and emailed |
| Site down, redesigned, or mostly unreadable | Run fails; the last good feeds stay up |
| Email fails | Feeds still update; the email is retried next run |

`jsb_feed.py` has the thresholds at the top. `state/events.json` is its memory; deleting it starts over.

## Tests

    pip install pytest icalendar && pytest
