# Flight Tracker — Plan & Roadmap

Private tool for Ala (later maybe a few friends). Not commercial, no affiliate programs. Only the code is public.
Built with Claude Code. Hosting: Vercel Hobby (web) + GitHub Actions (fetcher) + free Postgres.

---

## 1. Goals

**Part 1: Tunisia mode**
- Find very cheap **direct** flights to Tunisia, then back.
- Origins: BSL (Basel), SXB (Strasbourg), FKB (Karlsruhe). "Only if really cheap" origins: STR (Stuttgart), FRA (Frankfurt), ZRH (Zurich).
- Destinations: TUN (Tunis), NBE (Enfidha), MIR (Monastir). Not DJE, not SFA.
- Search window: rolling 12+ months.
- Trip length is configurable. Default 2–5 nights. Sometimes a weekend, sometimes longer.
- Outbound and return airports may differ, e.g. fly BSL→NBE and return TUN→SXB.

**Part 2: Explore mode** (separated from Part 1 by a toggle in the UI)
- Origins: BSL, SXB, FKB. Destination: anywhere. Return may land at any of the 3 origins.
- Day patterns (presets, editable):
  - Fri evening after work → Sun (0 vacation days)
  - Thu evening after work → Sun (1 vacation day: Fri)
  - Fri evening after work → Mon (1 vacation day: Mon)
  - Custom: min/max nights, max vacation days
- **Stops allowed** in Explore mode. Even a long stopover (e.g. ~48h in another country) is fine.

**Both modes**
- Price history per flight and per trip.
- Alerts: below max price, lowest price ever seen, big drop vs recent median.
- Live 24/7, independent of Ala's laptop.

---

## 2. Decisions already made (do not change without asking Ala)

| Topic | Decision |
|---|---|
| Fetch risk | Ala accepts the ToS risk of reading airline/aggregator endpoints. Keep request volume low and polite. |
| Scheduler | GitHub Actions, **public** repo (unlimited minutes), hourly; plus a Docker worker on Ala's private laptop. *(Changed by Ala on 2026-11-30, was: private repo, 4× a day)* |
| Web hosting | Vercel Hobby, Next.js (same as PlanAla) |
| Baggage | Track the **raw cheapest fare**. Show bag policy as a label only (e.g. "personal item only"). |
| Stops | Tunisia: **direct only**. Explore: stops allowed, long stopovers OK. |
| Tunisian airports | TUN, NBE, MIR only |
| Alerts | Telegram bot (free) |
| Partnerships | **No affiliate/partner programs.** Kiwi Tequila is **not available**: Ala applied before and got no answer. Don't plan around it. The public GraphQL endpoint kiwi.com's own website uses is allowed (Ala, 2026-11-30). |
| Bot protection | **No workarounds**: no stealth or headless-browser tricks, no captcha solving, no proxy or IP rotation, no faked identities. A site that blocks plain requests is not used (Ala, 2026-11-30). |
| Explore sorting & price | Always sort **cheapest first**. Default max **€120 per trip (return)**, configurable per watch, can go much lower (e.g. €50). |
| Work end & half days | Normal finish **16:00**. Sometimes Ala can work a **half day**, which counts as 0.5 vacation day. |
| Alerts timing | **One Telegram message per run** with the best new deal, any time, no cap. Order: Tunisia under 3 vacation days → World to a place not visited yet (region boost) → short trip under 1 vacation day. *(Changed by Ala on 2026-12-01 and 2026-12-03, was: one message per deal)* |
| Currency / pax | EUR, 1 adult (make pax count a setting for later) |

---

## 3. What was tested on 2026-11-30 (before coding)

Live HTTP from the planning sandbox was blocked, so **real fetch tests must run inside GitHub Actions (Phase 0)**.
Route/price reality check via the Kiwi.com search (one-way, Jan–Mar 2027):

- **BSL → NBE, easyJet (U2), direct, from €47** one-way (personal item only). About 2 flights/week. Main Part 1 route.
- **SXB → TUN, Tunisair (TU), direct, ~€93–98** (cabin bag included).
- No direct STR/FRA/ZRH/FKB → TUN/NBE/MIR fare appeared in that sample. Phase 0 route discovery must confirm.
- Explore sample (Thu/Fri departure ≥17:00, 2–3 nights, direct): Ryanair from FKB and BSL (e.g. ZAG €46, STN €49, PMI €60 return), Vueling BSL→BCN €48, Wizz BSL→BUD €55, easyJet BSL→PRN/KRK/PMO/MAN, Volotea SXB→TLS/BOD.
  - **Takeaway:** easyJet, Vueling and Volotea matter as much as Ryanair/Wizz. They need a source.

Python libraries installed and inspected (they import fine):

- `ryanair-py` **3.0.0**: only exposes `get_cheapest_flights` / `get_cheapest_return_flights` (cheapest per destination from one origin).
  - For a cheapest-per-day calendar, call Ryanair's fare-finder endpoints directly with `httpx`. Use `ryanair-py` and the TS lib `@2bad/ryanair` (has `getCheapestPerDay`) as reference.
- `Flywizz` **0.1.0**: `WizzAir.get_timetable`, `get_return_timetable`, `get_fare_chart`, `explore_with_fares`, `cheapest_weekend`.
  - Full availability search raises `BotGateError`. Use timetable/farechart only.
- `fast-flights` **3.1.0** (Google Flights): `get_flights`, `create_query`, `FlightQuery`, `Passengers`, `integrations`.
  - In the EU, Google's consent cookie is needed or results come back empty.

Known dead ends (don't spend time here):
- Amadeus Self-Service: shut down 17 Jul 2026.
- Skyscanner API: partners with >100k monthly visitors only; caching forbidden.
- Travelpayouts: affiliate program, sparse cached data.

---

## 4. Architecture

```
GitHub Actions (hourly, public repo)  +  laptop worker (Docker, evenings)
  └─ fetcher/ (Python 3.12): both share one task queue in Postgres (leases, one lock per source)
       ├─ sources/: kiwi, google_flights, tunisair, volotea, ryanair, wizz   (one adapter each)
       ├─ writes one-way fares → Postgres (change-only history)
       ├─ trip engine: builds round trips from one-way legs (SQL + Python)
       └─ alerts → Telegram Bot API

Postgres (Neon free tier via Vercel Marketplace; verify current free limits at setup)

Vercel (Next.js, App Router, Tailwind)
  ├─ reads Postgres
  ├─ settings UI (watches, max prices, patterns)
  └─ "Refresh now" button → GitHub API workflow_dispatch
```

**Core idea: store one-way legs, compute trips.** Low-cost carriers price each direction separately.
- Store the cheapest fare per (origin, destination, date, flight).
- Round trips, open-jaw and day patterns are then just queries. No round-trip API calls are needed.

---

## 5. Data model (first draft; Claude Code may refine)

- `airports(iata PK, name, city, country, lat, lon, is_origin, origin_group)`. `origin_group` is `core` or `only_if_cheap`.
- `routes(origin, dest, carrier, source, weekdays int[], first_seen, last_seen, active)`. Discovered direct routes, so only real days get queried.
- `fares(id, origin, dest, dep_date, dep_time, arr_time, carrier, flight_no, stops, via text[], price_eur, bag_label, source, booking_url, first_seen, last_seen)`. Current/latest state per flight.
- `fare_history(fare_id, price_eur, seen_at)`. Appended **only when the price changes**, to stay inside the free DB limits.
- `watches(id, owner, mode 'tunisia'|'explore', origins[], dests[]|null, date_from, date_to, nights_min, nights_max, patterns jsonb, max_vacation_days numeric(3,1), max_price_eur, max_price_by_origin jsonb, max_stops, sort default 'price_asc', active)`.
- `origin_settings(iata PK, after_work_dep time, half_day_dep time)`. Editable in the UI (§6 defaults).
- `trip_cache(watch_id, out_fare_id, ret_fare_id, total_eur, vacation_days, computed_at)`. Optional, if queries get slow.
- `alerts_sent(watch_id, trip_key, reason, price_eur, sent_at)`. For dedupe.
- `runs(id, started_at, finished_at, source, requests, errors, notes)`. Health page plus budget tracking.
- `users(id, name, telegram_chat_id)`. Single user for now. Keep the column so friends can be added later.

---

## 6. Trip logic

**Vacation-day calculation** (counted in half days)
- A working day is Mon–Fri and not a Baden-Württemberg public holiday. Use the Python `holidays` package with `DE`, subdivision `BW`.
- Each working day fully between departure and return costs **1** day.
- **Departure day**, if it is a working day:
  - departure ≥ `after_work_dep[origin]` → 0
  - departure ≥ `half_day_dep[origin]` → 0.5 (half day off)
  - earlier → 1
- **Return day**, if it is a working day:
  - arrival early enough to reach work for the afternoon (arrival ≤ `half_day_return_arrival`, default 10:00) → 0.5
  - otherwise → 1
- `max_vacation_days` accepts halves (0, 0.5, 1, 1.5 …). The UI shows vacation cost per trip, e.g. "0.5 day".

**Departure-time defaults per origin.** A normal day ends at 16:00, a half day at ~12:00. Travel times are estimates; keep them editable in the UI.

| Origin | `after_work_dep` (earliest flight after a full day) | `half_day_dep` (earliest flight after a half day) |
|---|---|---|
| BSL | 18:00 | 14:00 |
| SXB | 18:00 | 14:00 |
| FKB | 18:15 | 14:15 |
| STR / FRA / ZRH | 19:30 | 15:30 |

Tunisia mode uses the same rules when its watch has a `max_vacation_days` set.

**Tunisia mode**
- Pair any outbound leg (origin group → TUN/NBE/MIR) with any return leg (TUN/NBE/MIR → origin group).
- Constraints: nights_min ≤ nights ≤ nights_max, plus optional max_vacation_days.
- Origins in `only_if_cheap` must also be under their own lower max price.

**Explore mode**
- Direct: pair legs X→D and D→Y, where X and Y are in {BSL, SXB, FKB}, matching a pattern.
- With stops: see Phase 5.

**Alert reasons**
1. `under_max`: total ≤ watch max price.
2. `all_time_low`: lowest total ever seen for that trip key, but only once ≥7 days of history exist for the legs (avoids noise from new data).
3. `big_drop`: ≥25% below the 30-day median for that route + month.

Alerts are sent **instantly** at the end of each fetch run (no digest).
- Dedupe: alert again for the same trip only if the price drops by another ≥€5.
- If one run produces many alerts, send the top 10 cheapest as separate messages, then one summary message with the count of the rest.

---

## 7. Fetch strategy & budget

**Pacing**
- Run every hour at :17 (4× a day while the repo is private). GitHub cron can be delayed, which is fine. Job limit 12 min.
- Actions minutes are unlimited on a public repo. The limit is now Neon: 100 CU-hours/month. Health shows the estimate, runs stop at 90%.
- And Neon's 5 GB/month of network transfer (the project was suspended on 2026-12-18 after 18 days): measured per run and page, trips
  rebuilt only where prices changed, Tunisia only from 80%, runs skipped from 95% (`docs/DECISIONS.md` 76 to 81).

**Tiered freshness**
- Next 60 days: every ~4.5 h.
- 61–180 days: once a day.
- 181–400 days: every 3 days, rotating slices.

**Politeness**
- 1–3 s jitter between requests, one source at a time, exponential backoff.
- Stop a source for the rest of the run after N consecutive errors.

**Source priority**
- Kiwi first (all Tunisia routes in few requests, Explore including stops), then Google, Tunisair, Volotea, Ryanair, Wizz. Tunisia tasks first in each.
- Ryanair and Wizz: use their own calendar endpoints. One call covers a month.
- Google Flights (`fast-flights`): only for route/date pairs known to have service, mostly easyJet, Tunisair, Nouvelair, Vueling, Volotea.

---

## 8. Roadmap

Each phase ends with a short demo to Ala (screenshot or Telegram message) before the next one starts.

> **Status 2026-11-30: all phases are built** (in one session, on Ala's request without demos in between). What remains is deployment:
> `docs/DEPLOY.md`. Choices made on the way: `docs/DECISIONS.md`.
>
> ☑ = built and tested · 🌐 = also verified against the live service · ☐ = only possible after deployment
>
> | Phase | Verified live (from the laptop) | Fixtures or local only | Open until deployed |
> |---|---|---|---|
> | 0 | Ryanair, Wizz, Google pages and calendar, easyJet 403 | | ☐ probe from a GitHub runner (the gate), ☐ scheduled runs fire |
> | 1 | Full 9-minute run: 210 requests, 815 fares (before the final scheduling order and the 31-day Google window) | Change-only history over days | ☐ Neon, ☐ 3 days of scheduled runs |
> | 2 | Tunisia trips from live prices (open-jaw included) | Telegram against a fake API, low and drop alerts | ☐ first real alert |
> | 3 | Web app in Chrome, desktop and phone width, live data | "Refresh now" only up to the missing token | ☐ Vercel, ☐ real workflow_dispatch |
> | 4 | Explore with Ryanair and Wizz (cheapest €41.98) | Google time-filtered calendars in the pipeline | ☐ Google Explore coverage over several days |
> | 5 | Self-transfer (FKB→STN→DUB→BSL €69.97) | Google connecting itineraries: one live page, pipeline by unit test | |
> | 6 | Friend login and isolation, PWA files | Source-failure alert, cleanup | ☐ install on a phone |

### ☑ Phase 0: Probes (1 evening)
- Create the private repo `flight-tracker` (monorepo: `fetcher/`, `web/`, `db/`, `.github/workflows/`).
- Add the `probe.yml` workflow (manual + cron every 6h for 2 days). It runs small probes and prints results:
  - Ryanair cheapest-per-day FKB→STN and BSL→ZAG for one month.
  - Wizz timetable BSL→BUD.
  - Google Flights BSL→NBE and SXB→TUN for 3 dates, with the EU consent cookie.
  - easyJet: look for a public fare/timetable endpoint (e.g. the low-fare finder their website uses). Note whether it is bot-gated.
  - Confirm that **scheduled** runs fire in a private repo on a free account.
- Output: `docs/sources.md`, a table of source / works from the GH runner? / blocked? / notes.
- **Gate:** if Google Flights is blocked from GitHub runners → STOP and ask Ala (options cost money, e.g. a proxy integration).

### ☑ Phase 1: Data foundation
- Create the Neon Postgres DB. Migrations in `db/` (plain SQL or Drizzle, whichever fits the web app best).
- Fetcher package: source adapter interface `fetch_oneway(origin, dest, date_from, date_to) -> list[Fare]`, plus `discover_routes(origin)`.
- Route discovery for all Part 1 origin/destination pairs (both directions). Fill `routes`.
- Fetch Part 1 fares for 12 months. Write `fares` and `fare_history` (change-only). Log to `runs`.
- Workflow `fetch.yml` on cron. Secrets: `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
- **Done when:** 3 days of scheduled runs, with no manual fixing, fill fares for BSL→NBE and SXB→TUN.

### ☑ Phase 2: Trip engine + Telegram (Part 1)
- Trip builder with nights range, vacation days and BW holidays.
- One default watch: Tunisia, core origins, 2–5 nights. Max price per origin group comes from Ala (§9). Until he answers, use €120 total for core origins and €80 for STR/FRA/ZRH.
- Telegram bot (via BotFather). Message shows route, dates/times, airline, total, reason, bag label, booking link.
- **Done when:** Ala receives a real alert and the dedupe works.

### ☑ Phase 3: Web app v1 (Vercel)
- Next.js + Tailwind, dark flight-search look *(Ala, 2026-11-30, was: same look as PlanAla)*. Single-password login (env var, httpOnly cookie, middleware).
- Toggle: **Tunisia | Explore**.
- Tunisia view:
  - Calendar heatmap with the cheapest trip per departure date.
  - Filters: origins, nights, max vacation days, max price.
  - Results table with booking link.
  - Price-history chart per trip/leg.
- Watches page: create/edit watches, max price per origin, patterns, after-work times.
- Health page: last runs, errors per source, Actions minutes used this month.
- "Refresh now" button → `workflow_dispatch` (fine-grained GitHub token in Vercel env).

### ☑ Phase 4: Explore mode, direct flights
- Discover all direct destinations from BSL/SXB/FKB (Ryanair/Wizz explore + route discovery for easyJet/Vueling/Volotea via Google).
- Fetch only pattern-relevant days (Thu/Fri out, Sun/Mon back). This keeps volume low.
- Open-jaw returns between BSL/SXB/FKB.
- Default Explore watch: patterns Fri→Sun, Thu→Sun, Fri→Mon; max **€120 per trip**; max 1 vacation day.
- UI:
  - Explore list sorted **cheapest first** (always the default sort), one row per trip, grouped by weekend if toggled.
  - Max-price slider and number input (any value, e.g. €40).
  - Optional map.
  - Filters: country/region, max price, pattern, max vacation days.

### ☑ Phase 5: Explore mode, with stops
- No Kiwi partner API. Three sources (3 added in Phase 7):
  1. **Self-transfer combos** from the stored one-way data: origin→hub direct + hub→destination direct (same on the way back).
     - Minimum connection 3h on the same day. A stopover of up to 48h is allowed as a setting (Ala is fine staying in the hub country).
     - Show a clear "self-transfer, separate tickets, no protection if delayed" warning on these trips.
     - Hubs to seed: STN, BGY, BCN, BUD, PMI, plus whatever Phase 4 shows as cheap.
  3. **Kiwi.com** connecting itineraries, also as "anywhere" search.
  2. **Google Flights** connecting itineraries for a short list of destinations Ala marks as interesting. This uses more requests, so keep the list small.

### ☑ Phase 6: Polish
- Friends: `users` + per-user watches + their own Telegram chat ID. Still password- or invite-only.
- Source health alerts (Telegram message if a source fails 3 runs in a row).
- PWA install. Monthly cleanup job for old `fare_history` once DB size passes 70%.

### ☑ Phase 7: More capacity and sources (2026-11-30)

| Part | State |
|---|---|
| Public repo: secret scan, log redaction, no town names | ☑ scanned; ☐ Ala decides about the commit e-mail in the history, then switches the repo to public |
| Hourly fetching, keepalive | ☑ workflows pass actionlint; ☐ first scheduled runs on GitHub |
| Neon guard | ☑ tested against Postgres; ☐ compare the estimate with Neon's own number after a week |
| Laptop worker (Docker) | ☑ end to end in a container against local Postgres with fixtures; ☐ on the private laptop |
| Kiwi.com | ☑ adapter; 🌐 probed live with a few requests; ☐ from GitHub and over days |
| Volotea, Tunisair | ☑ adapters; 🌐 probed live; ☐ over days |
| Transavia, Eurowings, Norwegian, easyJet, Nouvelair, Vueling | not used, see `docs/sources.md` |
| Merged fares (same flight = one fare) | ☑ tested |

### ☑ Phase 8: World and deal score (2026-12-01)

| Part | State |
|---|---|
| World watch: bands, vacation-day ranges, 12 months | ☑ tested; 🌐 12 sweeps and 10 detail searches live, 808 prices stored locally; ☐ from GitHub and over days |
| Deal score, labels, "usually" | ☑ tested; prior calibrated on stored fares; ☐ calibrate again after some weeks |
| One message per run | ☑ tested against a fake Telegram; ☐ first real one |
| Weekend / World switch, worldwide "To" and map | ☑ in Chrome with real data; ☐ on Vercel |

### ☑ Phase 9: Visited places, priorities, bridges (2026-12-03)

| Part | State |
|---|---|
| Visited map (Settings → Visited places), metro areas, hidden and dimmed in Explore | ☑ tested; ☑ in Chrome with the local data |
| New message order, region boost | ☑ tested; ☐ first real message |
| Bridge trips: labels, boost, Explore pattern, World sweeps, holidays on the calendars | ☑ tested; ☐ no bridge in the stored prices yet (they hold no holiday week); first World holiday sweeps come with the next runs |

---

## 9. Open questions (Claude Code: ask Ala, don't guess)

Answered on 2026-11-30: Kiwi API not available · Explore max €120/trip, cheapest first, configurable · finish 16:00 with occasional half days · instant alerts.

Still open:
1. Max price for **Tunisia** trips: core origins (BSL/SXB/FKB) and the only-if-cheap origins (STR/FRA/ZRH)? Defaults until answered: €120 / €80.
2. Travel times in the §6 table (work → airport incl. buffer): check that they are realistic.

---

## 10. Rules for Claude Code

STOP and ask Ala before:
- spending any money (proxies, Apify, SerpApi, Vercel Pro, GitHub minutes over the free quota);
- signing up for any partner/affiliate program;
- changing anything in §2 Decisions;
- raising request volume if projected Actions use exceeds ~1,600 min/month (private repo), or the Neon estimate 90%;
- deleting stored price history.

Otherwise:
- Work phase by phase, commit per step, keep `docs/sources.md` and this roadmap updated (tick phases off).
- Secrets only in GitHub/Vercel secrets, never in the repo.
- When a source breaks, fix the adapter. Other sources must keep working; one source failing never fails the whole run.
- Ala prefers complete, ready-to-copy files over partial snippets, and plain commands over scripts when commands are enough.