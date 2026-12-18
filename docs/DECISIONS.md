# Decisions

Choices made while building (2026-11-30) where PLAN.md left room. PLAN §2 is unchanged except for what Ala changed (marked there).

## Data and sources

1. **Google calendar RPC first, pages second.** The plan named `fast-flights` pages (2 MB for one date). The calendar endpoint behind
   the same site gives up to 61 days in 4 KB (31 used by default), optionally with a departure-hour filter. It is throttled easily (see `sources.md`),
   so pages remain for flight details and as Tunisia fallback. `fast-flights` builds the queries; the parsing is our own because 3.1.0
   ignores the "best flights" block and flight numbers.
2. **No bot-protection workarounds.** easyJet, Transavia, Eurowings, Norwegian (403), Nouvelair (encrypted key) and Wizz availability search (gate) are not used. A refusal opens the circuit breaker.
3. **Ryanair:** besides cheapest-per-day, the single-day search (all destinations, departure-time filter) and the round-trip search are
   used. Cheapest-per-day names only one flight per day and would hide the evening flight that Explore needs.
4. **Wizz** has no arrival times in the timetable: estimated from the distance, shown with `~`. Prices in CHF and other currencies are
   converted with the daily ECB rates (fixed fallback rates if the ECB is down).
5. **Google routes** are candidates from Wikipedia's destination lists of BSL, SXB and FKB. Seasonal ones start as `candidate`, are probed
   every 14 days and become `active` with the first direct fare; routes silent for 45 days go back.
6. **Fares are retired** (`active = false`, never deleted) when a newer answer contradicts them, and ignored when not seen for
   3/6/14 days depending on the tier. Otherwise outdated prices would trigger alerts.
7. **Flight details on a day price** survive a price change only when they are certain (same price as confirmed, or only flight that day).
8. **Priority by usefulness:** Tunisia core, Tunisia only-if-cheap (half as often), Tunisia candidates, connecting, then Explore and hubs.
   Inside a class the most overdue task wins, so a short budget delays everything a little instead of starving the far dates. Explore
   routes whose best trip costs more than 1.5× the max price are refreshed 3× less often, later dates that came back empty 2× less often.
   Tiers are targets; what does not fit the budget waits for the next run.
9. **Hub legs** come from Ryanair only, 120 days ahead, at most daily: one request per hub and weekend.

## Trips

10. **Unknown departure time** counts as a full vacation day and is marked "≤". A departure-hour filter is a safe lower bound.
11. **Landing before 03:00** counts as the evening before (editable). By the letter, a Sunday flight landing 00:40 Monday would cost half a day.
12. **After-work rule only on working days.** On a holiday any departure is fine.
13. **Pattern with weekdays** (Fri→Sun) means the same weekend (1 to 6 nights) unless it has its own nights range.
14. Added a fourth preset, **Fri half day→Sun**, switched off. The three presets of the plan stay after-work only.
15. **Open-jaw limit:** the strictest limit of the airports involved applies (BSL out, STR back → €80).
16. **Self-transfer** trips must fit the max price, beat the cheapest direct trip for the same dates and leave 12 h at the destination.
17. A trip's identity (`trip_key`) is airports + dates, without flight number and price, so dedupe survives new details.
18. The **trip engine exists once** (Python) and writes `trip_cache`; the web app only filters. Editing a watch needs the next run or "Recompute".

## Alerts

19. *(replaced by 64)*
20. An alert is remembered only after Telegram accepted it.
21. *(replaced by 60)*

## App and operations

22. *(replaced by 49)*
23. Result lists show trips within your limits; a chosen day, weekend or destination shows all its trips, the max price field overrides.
24. **Friends** log in with their own password (no user name); the owner's is `APP_PASSWORD`. Settings are owner-only.
25. **Cleanup never deletes by itself** (PLAN §10): it warns at 70%, deleting needs `confirm = DELETE`.
26. "Refresh now": at most every 30 minutes; "Recompute": every 3 minutes.
27. Migrations are plain SQL with a small runner; there is also a `migrate` workflow.
28. `pax` is stored but unused; all prices are for 1 adult.
29. *(replaced by 32)*
30. Recorded Google pages are reduced to the flight data: full pages contain the location of the requesting IP address.

## More capacity and sources (Phase 7, 2026-11-30)

31. **Client names; what "no bot-protection workarounds" means (decided by Ala, 2026-11-30; clarifies PLAN §2).** Google and Wizz **stay on**.
    - *Allowed:* a normal, fixed browser name, and Google's consent cookie. The cookie only accepts Google's cookie terms, as one would
      in a browser.
    - *Forbidden:* working around an actual block: 403 pages, captchas, rotating IP addresses, fake browser fingerprints.
    - In use: Kiwi, Volotea, Tunisair, Ryanair and easyJet's probe send `flight-tracker/1.0 (personal use)`. One test request each with
      that name failed for Wizz (no JSON) and Google (consent page), so these two send the Firefox name. Nothing rotates.
32. **Hourly cron in two lines.** A private repo would burn its 2,000 minutes within days, so there only the 4 old hours run (§10).
    Public = every hour. The switch is the `if:` in `fetch.yml`; nothing to change by hand.
33. **More runs, smaller runs:** caps per run are lower (Google 20, Ryanair 45, Wizz 35, Kiwi 40), so requests are spread over the day. How
    often a date is asked depends on the tiers, not on the number of runs or workers.
34. **Queue = `fetch_state`.** The planner computes what is due; the lease columns decide who does it (batches of 5, `FOR UPDATE SKIP LOCKED`,
    15 minutes). A lease also fails if somebody finished the task after planning. No second table to keep in step.
35. **Direct Neon address for fetchers.** Session advisory locks do not survive Neon's pooler, so `-pooler` is removed from the host name.
    The web app keeps the pooled one.
36. **Heartbeat only at the start and end of a run**, no connection in between: a polling worker would keep Neon awake. "on" on Health
    therefore means "seen within one interval plus 20 minutes".
37. **Trips and alerts run under one lock**, so two runs ending together alert once. A worker without Telegram token leaves the alerts to GitHub.
38. **Neon estimate = time awake × CU**: every run plus 5 idle minutes, overlaps once, plus 1 h a day for the app. Projection at the pace of
    the last 7 days. A skipped run still wakes the database for a moment (it has to look), which the estimate includes. Recompute is never skipped.
39. **Merging keeps one row per source** and groups them (`group_id`): each source's history and contradiction rules stay intact, readers
    take the cheapest. Key: flight number + date; sources without numbers by airline + departure minute. Ryanair, Wizz and easyJet
    sister codes count as one airline. Day prices without a flight (Google calendar, Tunisair) stay separate. History and all-time low
    use the cheapest source at each moment.
40. **Connecting trips must beat the nonstop** trip of the same destination and dates. Kiwi combinations of airlines that do not cooperate carry a warning.
41. **Kiwi:** an answer of 50 rows counts as cut off and retires nothing; Tunisia windows are 14 days and split when cut off. Explore
    looks 180 days ahead, refreshed 3× less often than the tier. Return searches need airports, so they use the cheapest known ones.
    The booking link is Kiwi's deep link (a search), because its booking links carry expiring tokens.
42. **Volotea price** = type R with fee: its minimum equals the advertised one. The files have no link per flight, so the button opens volotea.com.
43. **Tunisair dinars** use the fixed rate 3.4 (the ECB has none). One check: 211 TND = €62, Google had €64 on that route.
44. **Public logs:** IPs, database addresses, tokens and user names are redacted; answer bodies and watch names are no longer logged.
45. **Keepalive** enables `fetch`, `cleanup` and itself, but not a workflow you disabled by hand. That the API call restarts GitHub's 60 days
    is widely reported, not documented by GitHub.
46. **Volotea file names are alphabetical** (`AGP-SXB` for both directions). The 404s of the first GitHub run were ours: `SXB-AGP` does not
    exist, the route does. A 404 for the right name means "not served": the route becomes inactive, no error. The weekly discovery
    brings it back while Volotea lists it, so seasonal routes return (one request a week each).
47. **Guaranteed time:** Kiwi has the largest share (503 fares from 18 requests in the first run), Google a small one (from GitHub its
    calendar and pages fail mostly). Every enabled source gets at least 45 s, also when one before it overran. With the defaults:
    Kiwi 165 s, Google and Ryanair 60 s, the others 45 s. With many sources a run may end up to 45 s over its budget.
48. **Actions minutes:** a stored limit of 2000 is removed by migration 003; Health shows "unlimited".

## Look, search and map (2026-11-30)

49. **Flight-search look, dark only** (Ala's brief; replaces the PlanAla look, the light theme and its switch). Tokens in `globals.css`, one accent (sky), green and red
    only for prices and status, Geist self-hosted. No logos: airlines are circles with their code. "Log out" moved to Settings and Watches.
50. **Green and red:** under max, cheaper and "works" are green; dearer, above max and "failed" are red. The change on a card compares with
    the price before its last change. Telegram messages keep their format. Cards show whole euros, the details show cents.
51. **The browser filters.** A result page gets every stored trip of the watch once (at most 6000, about 190 KB compressed for 3,700 trips); filters, sorting, prices per
    date and per airline are pure functions (`lib/search.ts`). No edit asks the server or wakes Neon; only price histories of the cards on
    screen are fetched (`/history`), each once.
52. **Best** = price + 6 € per hour on the way + 25 € per vacation day. Unknown durations count as 12 h, and come last in **Fastest**.
    Durations respect time zones; estimated ones have `~`.
53. **Airline filter:** trips with at least one flight of a chosen airline, because the price beside it is the cheapest such trip. Unknown departure times pass a
    time filter only when their known lower bound is enough. **Self-transfer off** also hides Kiwi's combinations of airlines that do not cooperate.
54. **View deal** opens one link, or a short menu when there are several tickets: browsers block more than one new tab at a time.
55. **Explore opens with Everywhere** (one card per destination, cheapest first), with the map from 1024 px on. The strip shows weekends there and days in Tunisia.
56. **Map:** MapLibre 6.17.0 (every version up to 6.4.0 has a critical XSS advisory) and OpenFreeMap, reduced to land, water, borders and names in the app's colours. It is
    downloaded only when a map is shown (about 1 MB). The browser then talks to tiles.openfreemap.org; nothing about the trips is sent.
57. **Chosen destination** is its own address parameter (`place`). Destinations above the limit are grey and still tappable; an own max price hides
    dearer ones. A cluster stands at its cheapest destination; tapping it zooms in.
58. **No tiles** (style refused, tiles fail, 12 s without one, no WebGL): the simple map with a notice and "Try again".

## World and deals (2026-12-01)

59. **World needs return tickets.** Long-haul airlines sell them far below two one-ways, so one-way legs alone (PLAN §4) cannot cover it. Kiwi's
    return search is used in two steps: **sweeps** (`returnOnePerCityItineraries`: one price per city and departure week, no flights; table
    `city_offers`) and **details** (`returnItineraries` for the best finds: all flights). A ticket is stored as two fares sharing `bundle`, each with
    half the price; they never mix with one-way legs and never merge with the one-way price of a flight. Existing one-way fares are
    combined as well where they fit a band.
60. **Usually ~X €** (Tunisia: see 69) = (1 − w) × prior + w × stored median. *Prior* for a return trip, by great-circle distance:

    | Band | Formula | Example |
    |---|---|---|
    | under 2,500 km | 92.4 € + 0.0342 €/km | 1,000 km: 127 € |
    | 2,500 to 6,000 km | −128.8 € + 0.119 €/km | 4,500 km: 407 € |
    | over 6,000 km | 528.7 € + 0.0492 €/km | 9,000 km: 972 € |

    Fitted on 2026-12-01 to 771 medians (Ryanair/Wizz pairs per month and 808 sweep prices of 4 weeks in January, March, May, September): per band
    the line with the smallest sum of |log(price / line)|, median error 23 %. The base of the middle band is negative; inside the band
    the price never is. `python -m flight_tracker calibrate` fits it again to whatever is stored and prints it; Settings → "Distance prior" applies it.
    Four weeks of one day of prices is thin: run it again after some weeks.
61. **Median:** the exact route and calendar month once 7 days of it are known, otherwise destination country + calendar month, fully counted
    from 15 fares (fewer: share of 15). The country's median is a *factor*: every fare is divided by the prior of its own distance first.
    A plain country median made Barcelona look 62 % cheap because Tenerife was in it. One-way trips compare with one-way prices, return tickets
    with sweep prices.
62. **Score** = 1 − (price + penalties) / usually. The shown % and the labels use the raw price. *Deal* from 40 %, *possible mistake fare* from 60 %
    **and** at least half real data behind "usually". Penalties (editable): 10 € per vacation day where the band penalises them, 8 € per hour
    beyond 1.6 × the best known time, 20 € overnight layover (the whole of 01:00 to 05:00), 25 € separate tickets, 15 € per departure before 05:00.
63. **Bands** are measured from the airport one leaves from. *Near*: must contain a Saturday ("weekend"). *Far*: 5 to 8 vacation days; nights follow
    (first day + 2 = 7 to 8 + three weekends = 14), an own range wins. Sweeps ask for 7 to 9 nights there, which fits from any weekday.
    New York is far from Basel (6,170 km), Boston is not (5,860 km).
64. **One message per run and person** (if there is anything new). *(Order replaced by 72.)* Not for saving less than 25 €, a score below 20 %, or sweep prices without flights.
    Trips to the airports of a Tunisia watch only count there or as mistake fares. *Similar* = same destination, overlapping dates, within 10 €:
    one message, all of them remembered. Layout and links: see 70.
    The old alert kinds (under max, all-time low, big drop, summary) are gone.
65. **Sweeps** ask every week of the next 12 months per band, daily, 8 per run at most (about 160 a day); a one-month window returned only its first
    and last days for long-haul. Near asks for "anywhere" (Kiwi answers with its 85 most interesting cities); mid and far ask for 50 and
    75 airports by name (`airports.world`), because country names returned the alphabetically first airports. Other airports Kiwi names are
    added with the time zone of their neighbour. Details: 6 per run, for the best sweep finds without flights.
66. **A sweep price the detail search cannot confirm** (within 5 %, same dates) is removed. Kiwi counts nights at the destination, we from departure to
    departure, so details ask two nights shorter as well.
67. **World list:** best 3 trips per destination, band and month, at most 4,000, every destination at least once. No price limit is stored as 10,000.

## Worker retries (2026-12-01)

68. **Between two regular runs** the worker tries a source again: *busy in another run* every 5 minutes up to 6 times, *circuit opened on Throttled* once
    after 20 minutes. Each look only tests the lock; a run (of the freed sources alone, with its own request caps) starts when it is free. Retries
    do not move the schedule, a regular run replaces open ones, and `--once` does none. A blocked source (403) is not retried. Only
    the laptop worker does this; GitHub runs every hour anyway. Looks at a lock are not in the Neon estimate: at most 6 per interval and source,
    while another run keeps the database awake most of that time. A retry that fails counts for the "failed 3 runs in a row" message.

## Tunisia prices and message layout (2026-12-01)

69. **Usually in Tunisia** never uses the distance prior or its country factor (they said ~370 € for BSL→NBE, while our trips cost 80 to 150 €). It is the
    median of the trips stored by the last run (`trip_cache`, all watches, each trip once, sweep prices without flights left out): same origin
    and destination airport and calendar month of departure, else any airports of Tunisia within one month. Each needs 5 trips. With fewer there is
    no "usually" and no label. A trip that lands in Tunisia counts, in every watch, World included. The return airports may differ (open-jaw).
    *Possible mistake fare* needs the 60 % and a price at least 30 % below the lowest one stored **until 24 hours ago** for the route and month: today's
    find must not be compared with itself. Trips have no history, legs do: the lowest price is the sum of the cheapest way out and the cheapest way
    back in their months (`fare_history`, also fares that are gone), or the cheapest return ticket or sweep price. It is what a trip could have
    cost, so rather too low than too high. Nothing stored before: no mistake fare. The label ends after a day, then the price is part of the record.
    Every run recomputes all trips, `recompute` does it without requests. What was sent stays remembered.
70. **Message:** flag, category, % below usual · cities, nights, vacation days · OUTBOUND and RETURN (date, airports with times, stops, airline with number,
    price) · total and usually · at most 2 other dates · self-transfer line. 14 lines at most, no other emojis. An unknown time or airline reads "time on
    booking page", the price stays. "~" = estimated arrival, "(+1)" = next day. A return ticket has no price per direction (59), so its blocks say "price in
    the total". Buttons: one per ticket, two parts of a self-transfer are numbered, "Open in app" needs `WEB_URL`. If Telegram refuses a link, the message goes
    out without buttons. A flight number the cheapest source does not tell comes from another source of the same flight.

## Visited places, priorities, bridges (2026-12-03)

71. **Visited places** are stored per person and per *metro area* (`airports.metro` = lower(country code : city), generated): BBU and OTP are
    both `ro:bucharest`, all six London airports one place. Where an airport's own city name is another (Bergamo, Pendik, "Paris Orly",
    Charleroi, Weeze ...) `metro_city` names the city it serves, after the IATA metropolitan areas. Seeded once for the owner: Budapest,
    Bucharest, Zagreb (removing one keeps it removed). A visited place never makes a message, and its sweep finds are never looked up
    (that saves requests). Explore hides visited places unless "Hide visited" is switched off or the place is chosen by name; then they are
    dimmed. **Tunisia is exempt**: it is home, not a place to tick off, so marking Tunis visited changes nothing for the Tunisia watch.
72. **Message priority** (replaces the order of 64), one message per run, highest category that has something new:
    1. *Tunisia*: a Tunisia watch's trip with **fewer than 3 vacation days** whose price + 10 € per vacation day is at most "Alert below",
       or a possible mistake fare to Tunisia; cheapest effective price first.
    2. *World*: a deal of a World watch (any band) to a place not visited yet; deal score + region boost (73).
    3. *Short trip*: a deal of an Explore (Weekend) watch costing **less than 1 vacation day** (0 or 0.5), to a place not visited yet.
    Inside each category possible mistake fares come first; they never jump into a higher category. A bridge counts 10 points better (74). Layout: 70; a bridge replaces "N vacation days" there.
    Trips to Tunisia's airports only ever come from the Tunisia watch. Explore trips with 1 vacation day or more no longer make messages.
73. **Region boost:** World deals in Asia, Africa, Latin America, Eastern Europe and the Middle East rank 10 score points higher (as if 10 %
    cheaper); the rest of the world counts 0. Editable per region in Settings. Eastern Europe here includes the Balkans, the Baltic states and
    the Caucasus; Turkey and Iran count as Middle East, Egypt and the Maghreb as Africa; overseas parts of France count where they lie, the
    Canaries, Madeira and the Azores stay European (`fetcher/src/flight_tracker/regions.py`). Only the ranking changes: a trip still needs the
    deal label to make a message.
74. **Bridge** = a trip that spans a Baden-Württemberg holiday on a weekday (departure or return day included) and costs **0.5 to 2 vacation
    days**. Labelled "Bridge: Ascension Day + 1 vacation day" in the message and the app; 10 score points better inside its category and in
    World's best-3 list; for Tunisia, ranked by price, 10 € less. A trip with no vacation day at all is a long weekend, not a bridge.
    *Finding them:* Explore adds a "Bridge" pattern (any weekday, 2 to 5 nights, at most 2 vacation days, must contain a weekday holiday,
    above the watch's own vacation limit) to the prices fetched anyway: no extra requests. World sweeps every holiday separately for the
    near and middle bands: departures from 3 days before to the holiday (Easter as one window), about 10 windows a year, 2 bands, refreshed
    daily: about 20 sweeps a day more, inside the 8 sweeps per run. Settings: "Search around holidays" switches both off.
75. **Holidays** come from the Python package `holidays` (DE, BW, English names), as in the vacation math since Phase 1. Checked for 2026 to
    2028 against kalenderpedia.de, schulferien.eu and ferienwiki.de on 2026-12-03 (`tests/test_bridges.py`). The app has its own copy for the
    calendars (`web/src/lib/holidays.ts`, a test keeps both equal): add 2029 there before the end of 2027.

## Network transfer (2026-12-18)

Neon's free plan suspended the project after 18 days: 5 GB a month of network transfer (what the database sends) was used up. Every run
loaded every bookable fare to rebuild all trips, twice when Google detail pages ran, and every search page loaded its trips and fares with
the protocol's framing around each of 27 columns. Behaviour stays the same; what travels does not.

76. **Measured, not guessed.** Every result of a fetcher connection is counted per calling function from what arrived (values, plus 7 bytes
    a row and 4 a field; TLS not counted): `egress.py`. A run prints its total and the largest readers ("database egress: 1.1 MB in 113
    queries: db.load_legs 613.8 kB (10372 rows) ...") and stores it in `runs.egress_bytes` and `egress_daily` (reader `fetcher`). The app adds its own
    estimate per request after the response (reader `web`, `web/src/lib/egress.ts`). Compare the month with Neon's own number after a week,
    as for the compute estimate (38).
    *What dominated* (production-sized test data: 38,000 fares, 15,000 trips in 4 watches): `load_legs` 4.9 MB a run (9.8 MB with Google
    detail pages, which rebuilt every trip a second time), `load_offers` 1.4 MB, `deal_stats` 0.36 MB (0.7 with Google), `load_fetch_state`
    0.32 MB, `load_airports` 0.18 MB (loaded twice). A search page: 1.3 to 3.4 MB, mostly trips and fares, 85 kB of every airport.
77. **Trips are rebuilt where their inputs changed.** A rebuild first copies its inputs into temporary tables of its own session: the
    bookable legs (one per flight, as before), return tickets and sweep prices. Nothing travels. Their hashes are compared on the server
    with `trip_inputs`, the inputs of the last rebuild; only the routes that differ come back. That catches every change, whoever fetched it
    (GitHub or the laptop): new and different prices, flight details, fares retired or merged, and fares that went stale or departed. The
    routes give the destinations per watch; their legs, and nothing else, are loaded:
    - a Tunisia watch is rebuilt whole when any of its routes changed (open-jaw pairs any of its airports);
    - Explore with stops: a changed flight between home and a hub touches every place behind that hub, and the legs between home and a
      hub come along only for hubs that fly to one of the places;
    - usual prices are aggregated for those destinations only.
    Then the trips of those destinations replace their old ones. A run that changed nothing builds nothing and judges no message (unless
    one is due, 79): "no price changed: trips kept" on Health. **Everything** is rebuilt by the first run of each Berlin day, after a
    watch, a setting or a departure time changed, and on `recompute`. A worker's retry (68) never rebuilds everything; with nothing built
    yet it leaves the trips to a regular run.
    *The one difference:* a trip whose destination did not change keeps its "usually" and deal score until the next full rebuild, at most
    a day, where before every run rated all trips again. A test checks that a partial rebuild stores exactly what a full one stores when the
    usual prices do not move.
    Legs and sweep prices travel as one text field each (dates as days from today, times as HHMMSS): half the bytes, and without airline
    and source, which the trip engine does not read.
78. **The caps of a watch are applied in the database** (`trip_cache.shown`): the cheapest 6,000 trips, World's best 4,000 by score with
    every destination at least once (67). A partial rebuild cannot see the other destinations' trips, so the rule runs over all stored
    ones; trips beyond the cap stay hidden until others drop out. World's order is stored exactly (`rank_score`); a test compares it with
    `world.prune`. Everything that reads trips reads only shown ones.
79. **Messages are chosen from the stored trips.** The server sends only trips that could make a message, by the same rules and arithmetic
    as `alerts.candidates`: Tunisia under its vacation limit and under "Alert below" or a possible mistake fare, others worth a message
    (64), never what was reported before and is not clearly cheaper (the repeat rule). Their route and dates come from the trip key;
    `alerts.choose` decides as before, and only the trip that is sent loads its flights for the message. Exact deal numbers are stored for
    this (`deal_raw`). When a run found something to send, the next one looks again even if nothing changed, so that the second-best deal
    still goes out an hour later, as before. Trips rebuilt before the Google detail pages are judged at the end of the same run.
    The detail pages' targets (Google legs without times of the cheapest trips) come from the stored trips, after they were brought up to
    date with the run's prices.
80. **The app reads compact rows.** Trips and fares come as one text value per query (records, fields and list items split by ASCII
    control characters) and are decoded on the server into exactly the objects the pages had before; a script compared old and new
    queries over 15,000 trips, 9,500 fares and their histories. Nothing travels twice: a trip's airports and dates are in its key, a sweep
    price's Kiwi link is built from the trip, and a booking link that follows its source's pattern (Ryanair, Wizz, Kiwi one-way, Tunisair,
    Volotea) travels as "~" (the server compares the whole link first, so an unusual one is sent as it is). Only the airports a page names
    are loaded. Health asks for the Actions minutes only when the repository has a limit. Per page (test data): Tunisia 1.7 → 0.8 MB,
    Explore 1.3 → 0.5 MB, World 3.4 → 1.1 MB. The browser still gets every trip: filters, calendar and map work as before.
81. **Transfer guard**, next to the compute guard (38): the month's bytes (`egress_daily`, both readers) plus the pace of the last 7 days
    for the rest of the month, as "% of 5 GB" on Health. From **80 %** projected only Tunisia is fetched (its own tasks, no discovery),
    rebuilt and reported; the other watches keep their trips and are rebuilt in full by the next normal run. From **95 %** fetch runs are
    skipped. Tunisia is the last to go. One Telegram message when it starts and one when it ends; `recompute` by hand always runs.
    Settings: "Included transfer per month", "Only Tunisia from %", "Skip runs at % of transfer", "Save transfer near the limit".

**Estimate** (test data of production size, measured; the month at the current pace: 24 GitHub runs a day with Google, about 10 laptop
runs and 6 retries):

| | before | after |
|---|---|---|
| GitHub run with Google (40 to 120 routes changed) | 12.7 MB | 1.1 to 1.9 MB |
| run without changes | 7.3 MB | 0.35 MB |
| worker retry | 12.7 MB | 0.42 MB |
| full rebuild | 6.9 MB, every run | 3.5 MB, once a day |
| search page | 1.3 to 3.4 MB | 0.5 to 1.1 MB |

Fetcher at this size: about 15 GB a month before, 1.3 to 2.1 GB after. Neon measured 5 GB in 18 days (about 8 GB a month), so the real data
is about 0.55 of the test size: **about 8 GB a month before, 0.7 to 1.2 GB after for the fetcher, plus about 0.25 GB for the app at 10
search pages a day (0.6 GB before)**. Under 2 GB at the current run frequency; the guard keeps it under 5 GB in any case.

## Messages on fixed limits (2026-12-18)

Ala on the messages of 16 to 18 December (17 in two days, three of them the same Barcelona flight): "usually" said Barcelona 110 €, Prague
225 €, Hamburg 240 €, so ordinary prices were "40 % below usual". It is an estimate from distance and medians, and prices change with the
season and drop once a flight goes on sale. What Ala wants are real prices: Jeddah for 140 €, Istanbul for 70 €, Europe for 30 to 60 €.

82. **Messages use fixed limits on the real price, never "usually"** (replaces 72 and 73; the limits are replaced by the formula of 87). Highest category first, one message per run:
    1. *Tunisia*: under the watch's "Alert below" (now **100 €**, and the own limit of the airports, so FRA/STR/ZRH stay at 80 €) with
       **fewer than 4** vacation days. No euros per vacation day any more.
    2. *Priority places* (`priority_dests`: **Jeddah, Medina**): under **180 €** with at most **7** vacation days, visited or not.
    3. *Far away*: Asia, Africa, Latin America, the Middle East (Turkey and Egypt included), or **2,500 km** and more (the Canaries, the
       Americas): under **3.9 € per 100 km** of distance, at least 50 €. Istanbul (1,820 km, 70 €) and Jeddah (4,030 km, 140 €) are both
       about 3.5 to 3.9 € per 100 km; so Tashkent is 188 €, Cairo 110 €, Bangkok 356 €, Tokyo 370 €. No vacation limit beyond the bands.
    4. *Europe* (Eastern Europe included): under **50 €** with at most **1** vacation day, or 2 when the trip bridges a Baden-Württemberg
       holiday (74), so a holiday plus a weekend plus 1 or 2 days off makes a long trip.
    Inside a category: mistake fares first, then the lowest share of its limit, a vacation day counting 10 € and a bridge 10 % less.
    Visited places count only for 3 and 4. The deal label, "usually" and the score stay in the app for sorting; messages no longer use them.
    Checked against the messages of 16 to 18 December: of the 17, only Doha (155 €, limit 178 €) would have come.
83. **Possible mistake fare** = at most **half** the cheapest stored price of the same place on dates **more than a week away**, with at
    least **8** such dates known. Real prices of the same months instead of history: it works without the price history that was lost with the
    old database, and it is what a mistake fare is (a price far below every other date). It passes any price limit, not the vacation limits,
    and goes first only inside its own category. The message says "N % below every other date" and every message ends with "other weeks
    from X €", the cheapest of those dates. The server computes both for the trips it sends (`db.alert_trips`).
84. **Jeddah & Medina** is its own World watch with named places, so both are searched every week of the year: BSL, SXB, FKB and FRA, 3 to
    10 nights, at most 7 vacation days, 1 stop. Migration 008 adds it once (a flag keeps a deleted watch deleted). A watch of named places is
    rebuilt only when a route to those places changed.
85. **Frankfurt beyond Europe.** A World watch's extra origins (`far_origins`, "Beyond Europe also from") now count for every band but the
    nearest, and the World watch has FRA there: a long trip is worth the way to the bigger hub, Europe trips stay at BSL, SXB and FKB. World
    watches are searched by Kiwi only, so this adds FRA to Kiwi's sweeps and lookups; Ryanair and Wizz are not asked about FRA.
86. **Deal sites as tips.** No airline adds anything without a browser: Pegasus, Saudia, flynas, flyadeal, SunExpress and Condor
    answer a plain client with a block page (Cloudflare, Imperva, Akamai or 403, checked 2026-12-18 with one request each), and their
    flights reach us through Kiwi and Google anyway (the Doha message was Pegasus). What people find is new information, though:
    Travel-Dealz (economy flights, departures in Germany, Austria and Switzerland) and Fly4free (all of Europe; only items naming our
    region, Germany, Switzerland or "several European cities") publish RSS feeds that answer the honest client name. Secret Flying is
    behind a Cloudflare check and stays out; Urlaubspiraten and HolidayPirates are mostly packages. Every feed is read at most every 3
    hours (one request; `fetch_state` key `tips:<site>`, shared by GitHub and the laptop), only in a normal fetch run. The places a title
    names as destinations (cities of the airport table, German names, countries as their main airports; not where the flight starts,
    "von Wien", nor airline names, "Singapore Airlines") are stored in `tips`. Those 2,500 km or more from Basel join the places World's
    weekly sweeps ask for by name, the 20 newest of the last 14 days: Kiwi then looks from BSL, SXB, FKB and FRA, and only a real price
    under the limits of 82 makes a message. A tip alone never sends anything, and a failing site is noted, never a failed run.

## One price formula (2026-12-18)

87. **Messages use one formula, not fixed limits** (replaces the limits of 82; its order of categories, 83 to 86 stay). Ala's prices
    were examples of a curve, not limits. A trip is a deal when its real price is at most

        (cheap_base_eur 20 € + cheap_eur_per_km 0.03 € x km from Basel) x weight x (1 - 15 % x vacation days beyond the free ones)

    The line goes through Ala's examples: Jeddah 4,030 km 140 € (line 141 €), Istanbul 1,820 km 70 € (75 €), Europe 30 to 50 €
    (Prague 37 €, Barcelona 45 €); Tokyo for 200 € is 35 % under its line of 309 €, Budapest for 200 € more than four times over. Weights:
    Tunisia 1.7 (Enfidha about 100 €), Jeddah and Medina 1.3 (Jeddah about 180 €), everything else 1. Free vacation days: Tunisia 3.5,
    Jeddah and Medina 7, elsewhere one per 1,000 km in half days, at least 1 (Istanbul 1.5, Cairo 2.5, Jeddah 4, Tokyo 9.5), a bridge one
    more. Each day beyond costs 15 % of the deal price, so a cheap trip with a day too many still counts and nothing is cut off
    sharply. Distances count from Basel also for departures from Frankfurt: the way there is not free. The categories now only decide
    the order (Tunisia, Jeddah and Medina, far away, Europe); inside one, the trip with the lowest share of its deal price goes first,
    a bridge counting 10 % less. A Tunisia watch's "Alert below" becomes an optional cap ("Message cap"); migration 010 clears the 100 €
    that 008 had set. Checked against the 17 messages of 16 to 18 December: only Doha (155 €, line 157 €) would have come.

