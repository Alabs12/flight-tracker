# Sources

Checked live on **2026-11-30** from Ala's laptop network (Germany). **Not yet checked from a GitHub runner**: run `probe.yml` and
fill in the last column. Datacenter addresses are often treated more strictly than home or office lines.

| Source | Live check | Client name | Used for | From GitHub runner |
|---|---|---|---|---|
| Kiwi.com | ✅ 5 of 5 searches | honest | Tunisia (all routes), Explore with and without stops | ☐ |
| Volotea | ✅ schedule and station files | honest | Explore from SXB | ☐ |
| Tunisair | ⚠️ answers, calendar only partly filled | honest | SXB, FRA, ZRH ↔ TUN | ☐ |
| Ryanair | ✅ 300+ adapter requests, 0 errors | honest since Phase 7 (1 of 1) | Explore from FKB and BSL, hub legs | ☐ |
| Wizz Air | ✅ 130+ adapter requests, 0 errors | browser name; honest name: no JSON (1 request) | Explore from BSL and FKB | ☐ |
| Google Flights, result pages | ✅ every request with the cookie | browser name; honest name: consent page (1 request) | Flight details, Tunisia fallback | ☐ |
| Google Flights, calendar | ⚠️ works, rate-limited quickly | browser name; honest name: rate limit (1 request) | Tunisia, Explore | ☐ |
| ECB exchange rates | ✅ | | CHF and others to EUR | ☐ |
| Telegram | not tested (no token) | | alerts | ☐ |

**Not used** (2026-11-30, plain HTTP, honest client name, no workaround tried):

| Airline | Endpoint | Answer |
|---|---|---|
| easyJet | `www.easyjet.com/api/routepricing/v3/searchfares/GetLowestDailyFares` | 403 `Access Denied` (Akamai), again |
| Transavia | `www.transavia.com/en-EU/home/` | 403 "Attention Required" (Cloudflare) |
| Eurowings | `www.eurowings.com/en.html` | 403 "Just a moment" (Cloudflare challenge) |
| Norwegian | `www.norwegian.com/api/fare-calendar/calendar` | 403 "Are you human?" (Cloudflare) |
| Nouvelair | `webapi.nouvelair.com/api/` (found in the site's script) | Not called: every request needs an `X-API-Key` the browser encrypts with the current time. Reproducing it would be a workaround. Homepage: 200 |
| Vueling | `apiwww.vueling.com/api/FlightPrice/GetAllFlights` | host no longer exists. `www.vueling.com/en/price-calendar` 200, but the endpoint behind it is not in the page or its calendar script, and the site loads an Akamai sensor. Not dug further |

easyJet, Vueling and Nouvelair are covered by Kiwi and Google, Eurowings, Transavia and Norwegian too as far as they fly from our airports.

**Checked again 2026-12-18** (one request each, honest client name), for Jeddah, Medina and far trips:

| Site | Answer | Used |
|---|---|---|
| Pegasus `www.flypgs.com`, `web.flypgs.com/pegasus/cheapest-fare` | 403 | no; Pegasus comes through Kiwi |
| AJet, flydubai, Turkish Airlines | no answer within 20 s | no |
| Saudia | "Pardon Our Interruption" (Imperva) | no |
| flynas, flyadeal, SunExpress | 403 (Cloudflare) | no |
| Condor | 403 "Access Denied" (Akamai) | no |
| Air Arabia | 200 | no: no route from our airports |
| Secret Flying feed | 403 "Just a moment" (Cloudflare) | no |
| Travel-Dealz `travel-dealz.de/kategorie/economy-class/feed/` | 200 RSS | **tips** (DECISIONS 86) |
| Fly4free `www.fly4free.com/feed/` | 200 RSS | **tips**, items naming our region only |
| Urlaubspiraten, HolidayPirates feeds | 200 RSS | no: mostly packages and hotels |
| AZair | 200 | no: a search site; Kiwi covers low-cost combinations |

## Kiwi.com

- `POST api.skypicker.com/umbrella/v2/graphql?featureName=SearchOneWayItinerariesQuery`, the query of its own website. No login, key or cookie.
  Introspection is disabled (400).
- Several origins × several destinations × a date range in one request, with flight numbers, local times and bag info.
- No destination = anywhere, one itinerary per destination (BSL Friday after 18:00, max 2 stops, max €80: 11 rows). Departure time is respected.
- No origin ("from anywhere back to BSL"): 0 rows. With a list of origins it works (11 airports, 2 days: 47 rows).
- Never more than 50 rows although 300 were asked for: treated as cut off.
- **Return search** `returnItineraries` (2026-12-01, 12 of 12): nights range, all flights of both directions, at most 50. Airports of the two
  directions may differ unless `allowChangeInboundSource` / `allowChangeInboundDestination` are false.
- **One per city** `returnOnePerCityItineraries` (2026-12-01, 19 of 19): price, dates, city with coordinates, no flights; 80 to 85 cities. Without
  destination Kiwi picks well-known ones. Country ids return the alphabetically first airports; airport ids work. One week: 62 to 71 of 75 long-haul
  airports; a whole month: only its first and last days.
- `kiwi.com/deep?...&return=` forwards to the return search.
- Prices include Kiwi's margin: BSL→NBE 3 Feb €47, Google had €32. The merge keeps the cheaper one.
- `kiwi.com/deep?from=&to=&departure=` answers 302 to the matching search: used as booking link.
- Nothing is known yet about its rate limit. A refusal (403) or 429 opens the circuit breaker.

## Volotea

- `json.volotea.com/dist/schedule/SXB-TLS_schedule.json` (static, Amazon S3, 400 KB; names are alphabetical: `AGP-SXB` 200, `SXB-AGP` 404): both directions, 11 months, 794 flights.
- `json.volotea.com/dist/stations/stations.json`: markets per airport. From our airports only SXB: 26 direct, 19 connection markets.
- Types R (public), S and SP (Megavolotea). R `PriceWithFee` minimum 19.00 = the advertised "from" price 19.0.

## Tunisair

- `GET flights.tunisair.com/en/prices/per-day?date=2027-02-01&from=TUN&to=SXB&tripDuration=0&tripType=O`: month calendar as HTML in JSON.
  TUN→SXB: 8 days from 211 TND. SXB→TUN for the same month: empty, although the flights exist, so a missing day proves nothing.
- `per-month`: "No flights found" for SXB→TUN. Not used.

## Ryanair

- `farfnd/v4/oneWayFares/{o}/{d}/cheapestPerDay`: one route and month. **Ignores** departure-time filters; no flight number.
- `farfnd/v4/oneWayFares` for one day with `outboundDepartureTimeFrom`: all destinations of an origin, with flight numbers.
- `farfnd/v4/roundTripFares`: all destinations, both legs priced separately. `limit=50` and `200` are rejected (`InvalidLimit`); without it
  60 rows came back.
- `views/locate/searchWidget/routes/en/airport/{o}`: 404 means "not served" (SXB, STR, FRA, ZRH, TUN, NBE, MIR).
- So Ryanair has nothing to Tunisia from our origins.

## Wizz Air

- `search/timetableV2` (both directions in one call) and `asset/map`, through Flywizz' transport. API version found by itself (29.27.0).
- Windows: 42 days worked, 69 days answered `InvalidTimeDateRange`. We ask for one month.
- Prices in the currency of the outbound's origin (CHF from BSL, also for the return leg of the pair). No arrival times.
- `search/search` (full availability) is behind a bot gate: not used.

## Google Flights

- **Without cookie:** redirect to `consent.google.com`, no data. **With `SOCS` + `CONSENT` cookie:** full page. Plain `httpx` is enough.
- **Result page** (2 MB): times, flight numbers, several airlines. A day without flights lists nearby dates with prices, which the fallback uses.
- **Calendar** `GetCalendarGraph`: price per day, optional departure-hour filter. Errors seen:
  - `[13]` with an `ErrorResponse` inside: the same query worked minutes later. One retry after 8 s.
  - bare `[13]` or `[9]`: after bursts (about 50 requests in 3 minutes; later also after 14 in a row). Every query failed then, with
    recovery after 10 to 30 minutes. No retry, the circuit breaker opens.
- **Window size:** outside the throttled phases, windows up to 31 days worked 6 of 6 times, 43 to 61 days about 5 of 15. The direct
  comparison at the end ran into the rate limit, so this is *likely, not proven*. Default 31 days ("Google calendar window" in Settings).
- `GetShoppingResults` (details as JSON): always `[13]`, not used.
- **When the calendar fails** in a run, result pages refresh the Tunisia routes concerned (up to 25 pages). Tested live: 14 pages gave
  Tunisia prices including the main route BSL→NBE. Explore then simply waits for the next run.
- We never rotate addresses, cookies or identities to get around the limit. If it stays: lower the request cap, raise the pause.

## easyJet (Phase 0 probes)

| Tried | Answer |
|---|---|
| `/ejavailability/api/v1/availability/query` | 403 `Access Denied` (Akamai, errors.edgesuite.net) |
| `/api/routepricing/v3/searchfares/GetLowestDailyFares` | 403 `Access Denied`, also on the Phase 7 re-check |
| `/en/cheap-flights/basel/enfidha` | 403 `Access Denied` |
| `/ejcms/cache15m/api/routes/get/v1`, `/ejcms/nocache/api/lowestfares/get/` | 404 |
| `/api/routepricing/v3/searchfares/GetAllFares`, `/homepage/api/fares/lowest` | 404 |

The probe keeps checking one endpoint.

## Routes to Tunisia

| Route | Seen live | Airline |
|---|---|---|
| BSL→NBE, NBE→BSL | ✅ Wed and Sun | easyJet |
| BSL→TUN, TUN→BSL | ✅ | Nouvelair |
| SXB→TUN, TUN→SXB | ✅ | Tunisair, Nouvelair |
| FRA→TUN | ✅ (Kiwi) | Tunisair, Nouvelair |
| FRA→MIR | ✅ (Kiwi) | Nouvelair |
| all other pairs | none in Kiwi's first 50 rows for Feb 2027 (may be cut off) | Kiwi asks all pairs every time; Google candidates every 14 days |

## Fixtures

`fetcher/tests/fixtures`: `probe/` (probe answers), `live/` (a real Ryanair + Wizz run), `live_google/` (a run with half-refused calendar),
`google/` (single pages and calendars), `new_sources/` (Kiwi, also sweeps and return tickets), `worker/` (Kiwi, Volotea, Tunisair for a whole worker run). Scrubbed: no cookies, tokens or location of the requester.
