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

**Tunisia: Message cap** (empty): optional, never a message above this. The deal price itself comes from the formula below.

**Messages** (DECISIONS 87): one per run at most, only for a deal by one formula on the real price:

    deal price = (20 € + 0.03 € per km from Basel) x weight x (1 - 15 % per vacation day beyond the free ones)

| | Category, in this order | Weight | Free vacation days | Examples of the deal price |
|---|---|---|---|---|
| 1 | Tunisia | 1.7 | 3.5 | Enfidha 100 €, Tunis 96 € |
| 2 | Jeddah, Medina (visited or not) | 1.3 | 7 | Jeddah 183 €, Medina 175 € |
| 3 | Far away: Asia, Africa, Latin America, Middle East, or 2,500 km and more | 1 | 1 per 1,000 km | Istanbul 75 €, Cairo 105 €, Doha 157 €, Tokyo 309 € |
| 4 | Europe | 1 | 1 (2 for a bridge over a BW holiday) | Prague 37 €, Barcelona 45 €, Budapest 46 € |

The line goes through Ala's own examples: Jeddah 140 € and Istanbul 70 € were deals, Europe is 30 to 50 €, Tokyo for 200 € is far
under it, Budapest for 200 € four times over. Distances count from Basel also for trips from Frankfurt (the way there is not free);
Frankfurt, Stuttgart and Zurich keep their own lower Tunisia limit (80 €). A **possible mistake fare** costs at most half the cheapest stored
price of the same place on dates more than a week away (8 such dates known at least): a message even above the line, not with too many
vacation days, and first inside its category. Visited places count for 3 and 4 only. The same trip comes again only 10 € cheaper;
similar dates of a place within 10 € are one message.

**Visited places** (Settings → Visited places, `/settings/visited`, every person their own): a world map of every city we know. Click a city to
switch it, a country to mark all of it (asks first); or search by city, country or airport code. Airports of one city count as one place.
Visited places never make a message (Tunisia excepted) and are hidden in Explore unless "Hide visited" is off.

**World watches** have distance bands instead of nights, patterns and dates (the next 12 months are always searched):

| Band | Nights | Vacation days | Stops | |
|---|---|---|---|---|
| under 2,500 km | 2 to 4 | any, cost points | 1 | must contain a Saturday |
| 2,500 to 6,000 km | 4 to 9 | any, cost points | 1 | |
| over 6,000 km | follow (7 to 14) | 5 to 8, others are not shown, no points | 2 | |

"Beyond Europe also from" adds airports to every band but the nearest: the World watch has Frankfurt there (a long trip is worth the way to
a big hub; Europe stays local). **Jeddah & Medina** is a World watch of named places: BSL, SXB, FKB and FRA, 3 to 10 nights, at most 7
vacation days, 1 stop, every week of the year.

## Settings (app → Settings, owner only)

Stored in `app_settings`. Only changed values are stored; the defaults live in `fetcher/src/flight_tracker/config.py` and
`web/src/lib/settings.ts` (keep both in step).

| Key | Default | Meaning |
|---|---|---|
| departure times per origin | BSL, SXB 18:00/14:00 · FKB 18:15/14:15 · STR, FRA, ZRH 19:30/15:30 | Earliest flight after a full / half day (table `origin_settings`) |
| `half_day_return_arrival` | 10:00 | Landing on a working day by then costs 0.5 day |
| `night_arrival_cutoff` | 03:00 | Landing before then counts as the evening before |
| `alert_redrop_eur`, `alert_group_eur` | 10, 10 | Repeat only when this much cheaper; similar = within this |
| `cheap_base_eur`, `cheap_eur_per_km` | 20, 0.03 | The deal price at a distance: base + € per km from `home_airport` (BSL, code only) |
| `tunisia_weight`, `priority_weight` | 1.7, 1.3 | Tunisia and the priority places may cost this many times the line |
| `priority_dests` | JED MED | Priority places, second in line, visited or not |
| `tunisia_free_days`, `priority_free_days`, `km_per_free_day` | 3.5, 7, 1,000 | Free vacation days; elsewhere 1 per this many km, at least 1 |
| `bridge_extra_days`, `vacation_penalty_pct` | 1, 15 | A bridge has a free day more; each day beyond lowers the deal price by this % |
| `unusual_regions`, `unusual_min_km` | asia africa latin_america middle_east, 2,500 | Third in line, before Europe: these regions or this far |
| `mistake_factor`, `mistake_min_dates` | 0.5, 8 | Possible mistake fare: at most this share of the cheapest other week, with that many other dates known; passes the line |
| `bridge_boost`, `bridge_max_days` | 10, 2 | A bridge (0.5 to 2 vacation days over a holiday) ranks as if this many % cheaper |
| `bridge_search` | on | Explore's "Bridge" pattern and World's sweeps around holidays (about 20 a day) |
| `deal_pct`, `mistake_pct` | 40, 60 | % below usual for the labels and sorting in the app (not for messages) |
| `deal_penalties` | vacation_day 10, slow_hour 8, slow_factor 1.6, overnight_layover 20, self_transfer 25, night_departure 15 | € added before comparing |
| `deal_prior` | see DECISIONS 60 | Expected return price by distance. Not used for Tunisia (DECISIONS 69) |
| `deal_full_fares`, `deal_full_days` | 15, 7 | Stored data that replaces the prior |
| `world_sweeps_per_run`, `world_details_per_run`, `world_sweep_hours` | 8, 6, 22 | World requests |
| `tip_feeds`, `tip_hours`, `tip_days`, `tip_max` | travel-dealz fly4free, 3, 14, 20 | Deal sites read every 3 hours; far places they name are swept by name for 14 days, the 20 newest (DECISIONS 86) |
| `source_fail_alert_runs` | 3 | Message when a source fails this often in a row |
| `hubs` | STN BGY BCN BUD PMI | Self-transfer airports |
| `min_connection_minutes` | 180 | Between separate tickets |
| `min_dest_hours` | 12 | Shortest stay at the destination on self-transfer trips |
| `hub_horizon_days` | 120 | How far ahead hub flights are fetched |
| `run_budget_seconds` | 480 | Fetch time per run; the job is killed at 12 minutes |
| `source_shares` | kiwi .45, google .15, tunisair .08, volotea .07, ryanair .15, wizz .10 | Time per source; unused time moves on. A run with fewer sources shares the whole time |
| `min_source_seconds` | 45 | Guaranteed to every enabled source, taken from the larger shares. 0 = off |
| `max_requests` | kiwi 40, google 20, tunisair 10, volotea 8, ryanair 45, wizz 35 | Request cap per run (24 runs a day) |
| `pacing_seconds` | kiwi 3-6, google 4-8, tunisair and volotea 2-4, ryanair and wizz 1-3 | Random pause between requests |
| `google_window_days` | 31 | Days per calendar request (7 to 61); longer ones failed more often |
| `google_detail_pages` | 10 | Pages per run for flight times of the cheapest trips |
| `google_fallback_pages` | 25 | Pages per run when the calendar fails for Tunisia |
| `breaker_threshold` | 4 | Errors in a row that stop a source for the run |
| `kiwi_horizon_days` | 180 | Explore days ahead at Kiwi (Tunisia: `horizon_days`) |
| `kiwi_max_stops` | 2 | Stops per direction, for watches that allow stops |
| `kiwi_slowdown` | 3 | Explore searches at Kiwi run this many times less often than the tier |
| `kiwi_return_dests` | 25 | Airports per return search |
| `lease_minutes` | 15 | After this long the tasks of a crashed worker are free again |
| `disabled_sources` | none | `kiwi`, `google`, `tunisair`, `volotea`, `ryanair`, `wizz` |
| `horizon_days` | 400 | Look-ahead |
| `tier1_days`, `tier2_days` | 60, 180 | Every 4.5 h / once a day / every 3 days |
| `expensive_route_factor`, `_slowdown` | 1.5, 3 | Dear Explore routes are refreshed less often |
| `pax` | 1 | Reserved; prices are per adult |
| `db_limit_mb`, `db_warn_pct` | 512, 70 | Database warning |
| `actions_minutes_limit`, `_warn` | 0, 1600 | Health page. 0 = unlimited (public repo); private repo: 2000 |
| `neon_cu_hours` | 100 | Included per month; 0 = no limit and no guard |
| `neon_compute_cu` | 0.25 | Must match the fixed size in Neon |
| `neon_idle_minutes`, `neon_other_hours_day` | 5, 1 | Idle time after a run; hours a day for visits to the app |
| `neon_warn_pct`, `neon_skip_pct` | 70, 90 | Warning on Health; fetch runs are skipped |
| `neon_guard` | on | Off = never skip |
| `neon_transfer_gb` | 5 | Network transfer included per month (what the database sends, GB of 10⁹ bytes); 0 = no limit and no guard |
| `egress_tunisia_pct`, `egress_skip_pct` | 80, 95 | Projected transfer of the month: from the first only Tunisia is fetched, rebuilt and reported; from the second fetch runs are skipped |
| `egress_guard` | on | Off = never save transfer |
| `run_overhead_seconds` | 75 | Job setup time in the minutes estimate |

Without a field in the app (insert into `app_settings` by SQL if ever needed): `tier1_hours` 4.5, `tier2_hours` 22, `tier3_hours` 70,
`stale_days` [3, 6, 14], `bridge_nights` [2, 5], `browse_factor` 1.5, `trips_per_out_date` 12, `max_cached_trips` 6000.

At the defaults Neon is awake about 14 minutes an hour: roughly 43 CU-hours a month at 0.25 CU, plus 8 for the app. The laptop adds little
as long as its runs overlap the idle time.

**Network transfer** (DECISIONS 76 to 81): a run reads about 1 to 2 MB (one full rebuild a day about 3.5 MB), a search page 0.5 to 1 MB:
roughly 1 to 1.5 GB a month of Neon's 5. Health shows "Neon transfer this month" with the projection, and every run its own "MB read";
`python -m flight_tracker run` prints which queries read what. Trips are rebuilt only for destinations whose prices changed; everything
once a day (first run after midnight, Berlin), after a change of watches or settings, and with "Recompute results".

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
| Laptop worker (`.env.worker`) | `DATABASE_URL` | required; Telegram variables optional |
| Laptop worker | `WORKER_NAME`, `WORKER_SOURCES`, `WORKER_INTERVAL_MIN`, `WORKER_RUN_ON_START` | laptop · google,kiwi · 90 · true |
| Local only | `fetcher/.env`, `web/.env.local`, `.env.worker` | git-ignored |
| Local only | `INSECURE_COOKIE=1` | lets `npm start` log in over plain http |
| Tests | `TEST_DATABASE_URL`, `REQUIRE_DB=1` | database must end in `_test` |

## In code

| What | File |
|---|---|
| Run times (cron, UTC) | `.github/workflows/fetch.yml` |
| Route candidates for Google | `db/seed/020_routes.sql` |
| Bag labels | `fetcher/src/flight_tracker/bags.py` |
| Weights of "Best" | `web/src/lib/search.ts` |
| Airline names | `telegram.py`, `web/src/lib/format.ts` |
| Login attempts (10 per 15 minutes), session length (60 days) | `web/src/lib/actions.ts`, `session.ts` |
