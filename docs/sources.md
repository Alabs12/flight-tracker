# Sources

Checked live on **2026-11-30** from Ala's laptop network (Germany). **Not yet checked from a GitHub runner**: run `probe.yml` and
fill in the last column. Datacenter addresses are often treated more strictly than home or office lines.

| Source | Live from laptop | Used for | From GitHub runner |
|---|---|---|---|
| Ryanair | ✅ 300+ adapter requests, 0 errors | Explore from FKB and BSL, hub legs | ☐ |
| Wizz Air | ✅ 130+ adapter requests, 0 errors | Explore from BSL and FKB | ☐ |
| Google Flights, result pages | ✅ every request with the cookie | Flight details, Tunisia fallback | ☐ |
| Google Flights, calendar | ⚠️ works, rate-limited quickly | Tunisia, Explore for easyJet, Vueling, Volotea ... | ☐ |
| easyJet | ❌ 403 bot protection | covered by Google Flights | ☐ |
| ECB exchange rates | ✅ | CHF and others to EUR | ☐ |
| Telegram | not tested (no token) | alerts | ☐ |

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

## easyJet

| Tried | Answer |
|---|---|
| `/ejavailability/api/v1/availability/query` | 403 `Access Denied` (Akamai, errors.edgesuite.net) |
| `/api/routepricing/v3/searchfares/GetLowestDailyFares` | 403 `Access Denied` |
| `/en/cheap-flights/basel/enfidha` | 403 `Access Denied` |
| `/ejcms/cache15m/api/routes/get/v1`, `/ejcms/nocache/api/lowestfares/get/` | 404 |
| `/api/routepricing/v3/searchfares/GetAllFares`, `/homepage/api/fares/lowest` | 404 |

Fallback: Google Flights, which lists easyJet (BSL→NBE U2 1273, live price €32 on 3 Feb 2027). The probe keeps checking one endpoint.

## Routes to Tunisia

| Route | Seen live | Airline |
|---|---|---|
| BSL→NBE, NBE→BSL | ✅ Wed and Sun | easyJet |
| BSL→TUN, TUN→BSL | ✅ | Nouvelair |
| SXB→TUN, TUN→SXB | ✅ | Tunisair, Nouvelair |
| all other pairs (FKB, STR, FRA, ZRH; MIR) | not answered (rate limit) | candidates, probed every 14 days |

## Fixtures

`fetcher/tests/fixtures`: `probe/` (probe answers), `live/` (a real Ryanair + Wizz run), `live_google/` (a run with half-refused calendar),
`google/` (single pages and calendars). Scrubbed: no cookies, tokens or location of the requester.
