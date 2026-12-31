# The Unofficial JSB Calendar Feed!

Turns the [Japan Society of Boston events page](https://www.japansocietyboston.org/events) into calendar
feeds that anyone can add to their calendar app.

**[Subscribe to the feeds](https://jsb-ics-event-feed.youcanjustdothings.net/)**: free, with no sign-up or email address.

This is a passion project and was not made in coordination with JSB. Make sure to refer to JSB's
true events page to confirm the latest on event offerings and event details. Hope this helps!

## Running your own copy

Your copy publishes its own feeds. It can also send you, and only you, a short email on days when something
is new, changed, or about a month away. The email is not a mailing list: it goes to the one address you set.

1. **Repo.** Create a public GitHub repo and push these files to `main`.
2. **Pages.** Settings > Pages > Source: **GitHub Actions**.
3. **Check it first.** Actions > Update feeds > Run workflow, leaving "Only show what was read" ticked.
   The run summary shows a table of every event. Compare it with the site.
4. **Email.** Sign up at [resend.com](https://resend.com) with the address that should get the emails
   (its free test sender only delivers to the account owner). Create an API key with sending access.
   In Settings > Secrets and variables > Actions, add `RESEND_API_KEY` and `EMAIL_TO`.
5. **Go live.** Run the workflow again with the box unticked. You get one "feed is running" email.
6. **Subscribe.** Open `https://<user>.github.io/<repo>/`, or your custom domain if you set one under
   Settings > Pages, and add the feeds you want. Set the domain before sharing the link.

It then runs every morning. GitHub emails you if a run fails.

## How it behaves

| Situation                                          | Result                                                                                   |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| Up to 16 hours                                     | One entry. With no end time listed, 2 hours is assumed and noted                         |
| Range under 4 days with daytime hours              | One entry per day ("day 1 of 2"). The site gives only the overall range, so check times  |
| Other JSB range up to 14 days                      | One all-day banner in the JSB feed                                                       |
| Partner event of 4+ days, or anything over 14 days | `long-runs` feed: a banner up to 14 days, otherwise opening day and last week. No emails |
| New event                                          | Emailed once. If it is under 30 days away, that is also its reminder                     |
| 30 days before                                     | Sign-up reminder, with any "registration closes..." sentence found on the page           |
| Time or venue changes, or cancelled                | Calendar updated and emailed                                                             |
| Page deleted                                       | Removed from the calendar and emailed                                                    |
| Site down, redesigned, or mostly unreadable        | Run fails; the last good feeds stay up                                                   |
| Email fails                                        | Feeds still update; the email is retried next run                                        |

In the email, ☀️ marks events that start before 4 PM and 🌇 those that start at 4 PM or later. 📖 is a book club
and 🎬 a film club.

The thresholds are in `jsb_feed/config.py`. `state/events.json` is its memory; deleting it starts over.

## Running it locally

With [uv](https://docs.astral.sh/uv/) installed:

    uv sync                      # set up the environment
    uv run jsb-feed --dry-run    # print what the site lists; writes and sends nothing
    uv run pytest                # run the tests
    uv run pre-commit install    # format, lint and test on each commit
    uv run pre-commit run --all-files    # the same checks, by hand

The checks are Ruff for Python, Prettier for HTML, Markdown and YAML, and the tests. GitHub runs them on each push
to `main`, and publishes the landing page if they pass. The daily run starts with the tests too.

A dry run reads several hundred pages with a pause after each, so it takes a few minutes. Without
`--dry-run` it updates `state/` and `public/` in the current folder, or in the one given with `--root`.

## License

[MIT](LICENSE). This covers the code, not the event details, which belong to JSB and the event hosts.
