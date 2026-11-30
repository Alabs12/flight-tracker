# Configuration

Three places: **watches** and **settings** in the app, **environment variables** for secrets, **code** for the rest.
App changes take effect with the next run; "Recompute results" on a watch page applies them to the stored prices within 2 minutes.

## Watches (app → Watches)

| Setting | Meaning | Default Tunisia | Default Explore |
|---|---|---|---|
| Active / Telegram alerts | Switch the watch or only its messages off | on | on |
| From / back to | Outbound and return may use different airports of this list | BSL SXB FKB STR FRA ZRH | BSL SXB FKB |
| Destinations | Tunisia: TUN NBE MIR only. Explore: empty = anywhere | TUN NBE MIR | anywhere |
| Max price per trip | Return price, 1 adult | 120 | 120 |
| Own limit per airport | Strictest limit of the airports involved wins ("only if cheap") | STR, FRA, ZRH: 80 | none |
| Nights from / to | Tunisia, and Explore when no pattern is enabled | 2 to 5 | 1 to 4 |
| Max vacation days | Half days allowed | no limit | 1 |
| Earliest / latest departure | Restrict the window | rolling 400 days | rolling 400 days |
| Day patterns | Weekdays out and back, when you can leave, own nights and vacation limits | - | Fri→Sun, Thu→Sun, Fri→Mon (after work); Fri half day→Sun (off) |
| Allow stops and self-transfer | Hub combinations and connecting fares | never | on |
| Longest stopover | Hours in the hub | - | 48 |
| Also check connecting flights to | Google itineraries with up to 2 stops, max 5 airports | - | none |

A new origin must first be added under Settings.

## Settings (app → Settings, owner only)

Stored in `app_settings`. Only changed values are stored; the defaults live in `fetcher/src/flight_tracker/config.py` and
`web/src/lib/settings.ts` (keep both in step).

| Key | Default | Meaning |
|---|---|---|
| departure times per origin | BSL, SXB 18:00/14:00 · FKB 18:15/14:15 · STR, FRA, ZRH 19:30/15:30 | Earliest flight after a full / half day (table `origin_settings`) |
| `half_day_return_arrival` | 10:00 | Landing on a working day by then costs 0.5 day |
| `night_arrival_cutoff` | 03:00 | Landing before then counts as the evening before |
| `alert_redrop_eur` | 5 | Alert again for the same trip only after this drop |
| `alert_big_drop_pct` | 25 | Below the 30-day median of route + month |
| `alert_atl_min_days` | 7 | History needed for "all-time low" |
| `alert_price_factor` | 1.25 | Low and drop alerts only up to max price × this |
| `alert_top_n` | 10 | Single messages per run, the rest is one summary |
| `source_fail_alert_runs` | 3 | Message when a source fails this often in a row |
| `hubs` | STN BGY BCN BUD PMI | Self-transfer airports |
| `min_connection_minutes` | 180 | Between separate tickets |
| `min_dest_hours` | 12 | Shortest stay at the destination on self-transfer trips |
| `hub_horizon_days` | 120 | How far ahead hub flights are fetched |
| `run_budget_seconds` | 540 | Fetch time per run; the job is killed at 12 minutes |
| `source_shares` | google .45, ryanair .30, wizz .25 | Time per source; unused time moves on |
| `max_requests` | google 35, ryanair 120, wizz 80 | Request cap per run |
| `pacing_seconds` | google 4-8, others 1-3 | Random pause between requests |
| `google_window_days` | 31 | Days per calendar request (7 to 61); longer ones failed more often |
| `google_detail_pages` | 10 | Pages per run for flight times of the cheapest trips |
| `google_fallback_pages` | 25 | Pages per run when the calendar fails for Tunisia |
| `breaker_threshold` | 4 | Errors in a row that stop a source for the run |
| `disabled_sources` | none | `google`, `ryanair`, `wizz` |
| `horizon_days` | 400 | Look-ahead |
| `tier1_days`, `tier2_days` | 60, 180 | Every run / once a day / every 3 days |
| `expensive_route_factor`, `_slowdown` | 1.5, 3 | Dear Explore routes are refreshed less often |
| `pax` | 1 | Reserved; prices are per adult |
| `db_limit_mb`, `db_warn_pct` | 512, 70 | Database warning |
| `actions_minutes_limit`, `_warn` | 2000, 1600 | Health page |
| `run_overhead_seconds` | 75 | Job setup time in the minutes estimate |

Without a field in the app (insert into `app_settings` by SQL if ever needed): `tier1_hours` 4.5, `tier2_hours` 22, `tier3_hours` 70,
`stale_days` [3, 6, 14], `alert_baseline_min_days` 5, `browse_factor` 1.5, `trips_per_out_date` 12, `max_cached_trips` 6000.

## People (app → Settings)

The owner logs in with `APP_PASSWORD`. Friends get a name, their own password and Telegram chat id, and see only their own watches.
A friend finds the chat id the same way (press Start in the bot, then `telegram-chat-id`). Unticking Active ends their session.

## Environment variables

| Where | Variable | |
|---|---|---|
| GitHub secrets | `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | |
| GitHub variable | `WEB_URL` | "Open app" button, optional |
| Vercel | `DATABASE_URL`, `APP_PASSWORD`, `AUTH_SECRET` | required; `AUTH_SECRET` at least 32 characters |
| Vercel | `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_BRANCH` | "Refresh now" |
| Local only | `fetcher/.env`, `web/.env.local` | git-ignored |
| Local only | `INSECURE_COOKIE=1` | lets `npm start` log in over plain http |
| Tests | `TEST_DATABASE_URL`, `REQUIRE_DB=1` | database must end in `_test` |

## In code

| What | File |
|---|---|
| Run times (cron, UTC) | `.github/workflows/fetch.yml` |
| Route candidates for Google | `db/seed/020_routes.sql` |
| Bag labels | `fetcher/src/flight_tracker/bags.py` |
| Airline names | `telegram.py`, `web/src/lib/format.ts` |
| Login attempts (10 per 15 minutes), session length (60 days) | `web/src/lib/actions.ts`, `session.ts` |
