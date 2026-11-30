# Decisions

Choices made while building (2026-11-30) where PLAN.md left room. PLAN §2 is unchanged.

## Data and sources

1. **Google calendar RPC first, pages second.** The plan named `fast-flights` pages (2 MB for one date). The calendar endpoint behind
   the same site gives up to 61 days in 4 KB (31 used by default), optionally with a departure-hour filter. It is throttled easily (see `sources.md`),
   so pages remain for flight details and as Tunisia fallback. `fast-flights` builds the queries; the parsing is our own because 3.1.0
   ignores the "best flights" block and flight numbers.
2. **No bot-protection workarounds.** easyJet (403) and Wizz availability search (gate) are not used. A refusal opens the circuit breaker.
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

19. **all_time_low and big_drop only up to 1.25× the max price.** Otherwise every €5 move on a €400 trip would be a message.
20. Trips inside the **summary** count as reported. An alert is remembered only after Telegram accepted it.
21. **Big drop** compares with the median of daily medians per route and month (`route_month_daily`, one row per day); at least 5 days needed.

## App and operations

22. PlanAla's source was not available here, so the look is a neutral one of its own (tokens in `globals.css`), light and dark.
23. Result lists show trips within your limits; a chosen heatmap day shows all its trips, the max price field overrides.
24. **Friends** log in with their own password (no user name); the owner's is `APP_PASSWORD`. Settings are owner-only.
25. **Cleanup never deletes by itself** (PLAN §10): it warns at 70%, deleting needs `confirm = DELETE`.
26. "Refresh now": at most every 30 minutes; "Recompute": every 3 minutes.
27. Migrations are plain SQL with a small runner; there is also a `migrate` workflow.
28. `pax` is stored but unused; all prices are for 1 adult.
29. `fetch.yml` uses four cron lines with different odd minutes instead of random sleeping, which would burn Actions minutes.
30. Recorded Google pages are reduced to the flight data: full pages contain the location of the requesting IP address.
