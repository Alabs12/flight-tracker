"""Google Flights with the EU consent cookie: everything without its own adapter
(easyJet, Vueling, Volotea, Tunisair, Nouvelair ...).

Two surfaces, both read with plain httpx:
- Calendar RPC (GetCalendarGraph): one ~4 KB request = cheapest direct price per day for up to 61
  days, optionally only departures from a given hour. It has no flight details.
- Result page (the fast-flights query, ~2 MB): all flights of one date with times and numbers.
  Used for the few legs that matter, and as fallback when the calendar is throttled.

The calendar has two kinds of error [13], both seen live on 2026-11-30:
- with an ErrorResponse inside: intermittent, the same query works a little later;
- bare, after a burst of requests: a rate limit. We slow down and stop, we never try to get around it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from typing import Any

from fast_flights import FlightQuery, create_query

from ..bags import bag_label
from ..http import CircuitBreaker, PoliteClient, SourceError, Throttled
from ..models import Fare
from .base import Discovery, ProbeResult, Source, run_probe

CONSENT_COOKIE = "SOCS=CAESHAgBEhJnd3NfMjAyMzA4MTAtMF9SQzIaAmRlIAEaBgiAo_CmBg; CONSENT=YES+cb.20220419-08-p0.cs+FX+111"
CALENDAR_URL = "https://www.google.com/_/FlightsFrontendUi/data/travel.frontend.flights.FlightsFrontendService/GetCalendarGraph?hl=en&gl=DE&curr=EUR"
SEARCH_URL = "https://www.google.com/travel/flights/search"
MAX_WINDOW_DAYS = 61
NONSTOP = 1  # calendar RPC: 0 = any, 1 = nonstop


@dataclass
class Itinerary:
    price: Decimal
    carrier: str
    flight_no: str
    dep_date: date
    dep_time: time
    arr_date: date
    arr_time: time
    stops: int
    via: list[str]


def page_query(origin: str, dest: str, day: date, max_stops: int = 0):
    return create_query(
        flights=[FlightQuery(date=day.isoformat(), from_airport=origin, to_airport=dest, max_stops=max_stops)],
        language="en",
        currency="EUR",
    )


def booking_url(origin: str, dest: str, day: date, max_stops: int = 0) -> str:
    return page_query(origin, dest, day, max_stops).url()


def slot_name(hour: int | None, connecting: bool = False) -> str:
    base = "day" if hour is None else f"from{hour:02d}"
    return f"c:{base}" if connecting else base


def hour_filter(clock: time) -> int:
    """Google filters by full hours; round up so that a filtered fare never leaves too early."""
    return clock.hour + (1 if clock.minute else 0)


# --- parsing -----------------------------------------------------------------------------------------


def parse_calendar(text: str) -> dict[date, Decimal]:
    """Dates without service come back with a null price and are left out."""
    try:
        rows = json.loads(text[text.index("[[") : text.rindex("]]") + 2])
        head = rows[0]
    except (ValueError, IndexError) as exc:
        raise SourceError(f"unreadable calendar answer: {text[:80]!r}") from exc
    if len(head) < 3 or head[2] is None:
        error = head[5] if len(head) > 5 and head[5] else ["?"]
        if len(error) > 1:
            raise SourceError(f"calendar error [{error[0]}] (intermittent)")
        raise Throttled(f"calendar error [{error[0]}] (rate limit)")
    payload = json.loads(head[2])
    out: dict[date, Decimal] = {}
    for item in (payload[1] if len(payload) > 1 else None) or []:
        price = item[2][0][1] if len(item) > 2 and item[2] and item[2][0] and len(item[2][0]) > 1 else None
        if price:
            out[date.fromisoformat(item[0])] = Decimal(str(price))
    return out


def _clock(value: list[int | None] | None) -> time:
    padded = [*(value or []), None, None]
    return time(padded[0] or 0, padded[1] or 0)


def extract_ds1(html: str) -> list[Any]:
    match = re.search(r'<script class="ds:1"[^>]*>(.*?)</script>', html, re.S)
    if not match:
        if "consent.google.com" in html[:200_000]:
            raise SourceError("consent page instead of results (cookie no longer accepted)")
        raise SourceError("result page without flight data (ds:1 missing)")
    script = match.group(1)
    if "errorHasStatus: true" in script[-200:]:
        raise SourceError("Google returned an error payload")
    body = script.split("data:", 1)[1]
    return json.JSONDecoder().raw_decode(body)[0]


def parse_page(html: str) -> list[Itinerary]:
    payload = extract_ds1(html)
    out: list[Itinerary] = []
    for index in (2, 3):  # "best flights" and "other flights"
        block = payload[index] if len(payload) > index else None
        for item in (block[0] if block else None) or []:
            try:
                price = item[1][0][1]
                legs = item[0][2]
                if not price or not legs:
                    continue
                first, last = legs[0], legs[-1]
                numbers = [f"{leg[22][0]}{leg[22][1]}" for leg in legs]
                out.append(
                    Itinerary(
                        price=Decimal(str(price)),
                        carrier=first[22][0],
                        flight_no="+".join(numbers),
                        dep_date=date(*first[20]),
                        dep_time=_clock(first[8]),
                        arr_date=date(*last[21]),
                        arr_time=_clock(last[10]),
                        stops=len(legs) - 1,
                        via=[leg[6] for leg in legs[:-1]],
                    )
                )
            except (IndexError, TypeError, ValueError):
                continue  # one odd row must not lose the others
    return out


def suggested_dates(html: str) -> dict[date, Decimal]:
    """A page for a day without flights suggests nearby operating dates with prices."""
    out: dict[date, Decimal] = {}

    def walk(node: Any) -> None:
        if not isinstance(node, list):
            return
        if len(node) >= 3 and isinstance(node[0], str) and re.fullmatch(r"\d{4}-\d\d-\d\d", node[0]):
            try:
                price = node[2][0][1]
            except (IndexError, TypeError):
                price = None
            if price:
                out[date.fromisoformat(node[0])] = Decimal(str(price))
            return
        for child in node:
            walk(child)

    payload = extract_ds1(html)
    walk(payload[6] if len(payload) > 6 else None)
    return out


# --- adapter -----------------------------------------------------------------------------------------


class GoogleFlightsSource(Source):
    name = "google"

    def __init__(self, http: PoliteClient, breaker: CircuitBreaker, page_breaker: CircuitBreaker | None = None) -> None:
        super().__init__(http, breaker)
        self.page_breaker = page_breaker or CircuitBreaker(breaker.threshold)
        self.http.client.headers["Cookie"] = CONSENT_COOKIE

    def calendar(self, origin: str, dest: str, date_from: date, date_to: date, *, dep_from_hour: int | None = None, carrier: str = "") -> list[Fare]:
        """One request. `carrier` is a hint for routes flown by a single airline."""
        if (date_to - date_from).days >= MAX_WINDOW_DAYS:
            raise ValueError(f"window too long: {date_from}..{date_to}")
        times = [dep_from_hour, 23, None, None] if dep_from_hour is not None else None
        segment = [
            [[[origin, 0]]], [[[dest, 0]]], times, NONSTOP, None, None, date_from.isoformat(),
            None, None, None, None, None, None, None, 3,
        ]  # fmt: skip
        query = [
            None,
            [None, None, 2, None, [], 1, [1, 0, 0, 0], None, None, None, None, None, None, [segment], None, None, None, 1],
            [date_from.isoformat(), date_to.isoformat()],
        ]
        compact = (",", ":")
        body = {"f.req": json.dumps([None, json.dumps(query, separators=compact)], separators=compact)}
        prices = self._calendar_prices(body)
        return [
            Fare(
                origin=origin,
                dest=dest,
                dep_date=day,
                dep_not_before=time(dep_from_hour) if dep_from_hour is not None else None,
                carrier=carrier,
                price_eur=price,
                bag_label=bag_label(carrier) if carrier else "",
                source=self.name,
                slot=slot_name(dep_from_hour),
                booking_url=booking_url(origin, dest, day),
            )
            for day, price in sorted(prices.items())
            if date_from <= day <= date_to
        ]

    def _calendar_prices(self, body: dict[str, str]) -> dict[date, Decimal]:
        for attempt in range(2):
            try:
                return parse_calendar(self.http.request("POST", CALENDAR_URL, data=body).text)
            except Throttled:
                raise  # asking again right away would make it worse
            except SourceError as exc:
                if attempt or "intermittent" not in str(exc):
                    raise
                self.http.backoff(2)  # about 8 s, once
        raise AssertionError("unreachable")

    def day_page(self, origin: str, dest: str, day: date, *, hours: list[int] | None = None, max_stops: int = 0) -> list[Fare]:
        """Cheapest itinerary of the day plus the cheapest one per departure-hour slot, with full details."""
        query = page_query(origin, dest, day, max_stops)
        response = self.http.request("GET", SEARCH_URL, params=query.params())
        found = [i for i in parse_page(response.text) if i.stops <= max_stops and i.dep_date == day]
        connecting = max_stops > 0
        if not found and not connecting:
            return self._suggested(origin, dest, day, response.text)
        out = []
        for hour in [None, *(hours or [])]:
            options = [i for i in found if hour is None or i.dep_time.hour >= hour]
            if not options:
                continue
            best = min(options, key=lambda i: (i.price, i.stops))
            out.append(
                Fare(
                    origin=origin,
                    dest=dest,
                    dep_date=day,
                    dep_time=best.dep_time,
                    arr_date=best.arr_date,
                    arr_time=best.arr_time,
                    dep_not_before=time(hour) if hour is not None else None,
                    carrier=best.carrier,
                    flight_no=best.flight_no,
                    stops=best.stops,
                    via=best.via,
                    price_eur=best.price,
                    bag_label=bag_label(best.carrier),
                    source=self.name,
                    slot=slot_name(hour, connecting),
                    booking_url=query.url(),
                    only_flight=len(found) == 1 and not connecting,
                )
            )
        return out

    def _suggested(self, origin: str, dest: str, day: date, html: str) -> list[Fare]:
        """No flight that day: the page names nearby operating dates with their price."""
        return [
            Fare(
                origin=origin, dest=dest, dep_date=other, price_eur=price, source=self.name, slot=slot_name(None),
                booking_url=booking_url(origin, dest, other),
            )
            for other, price in sorted(suggested_dates(html).items())
            if other != day
        ]  # fmt: skip

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        out: list[Fare] = []
        start = date_from
        while start <= date_to:
            end = min(date_to, start + timedelta(days=MAX_WINDOW_DAYS - 1))
            out += self.calendar(origin, dest, start, end)
            start = end + timedelta(days=1)
        return out

    def discover_routes(self, origin: str) -> Discovery:
        """Google has no route list: candidates are seeded and confirmed by their first direct fare."""
        return Discovery()

    def probe(self, today: date) -> list[ProbeResult]:
        start = today + timedelta(days=45)

        def calendar(o: str, d: str) -> str:
            fares = self.calendar(o, d, start, start + timedelta(days=30))
            if not fares:
                raise ValueError("no priced dates")
            return f"{len(fares)} dates, cheapest €{min(f.price_eur for f in fares)}"

        def page(o: str, d: str, day: date) -> str:
            response = self.http.request("GET", SEARCH_URL, params=page_query(o, d, day).params())
            found = parse_page(response.text)
            if found:
                return "; ".join(f"{i.flight_no} {i.dep_time:%H:%M} €{i.price}" for i in found[:3])
            return f"no flight that day; nearby: {', '.join(f'{k} €{v}' for k, v in sorted(suggested_dates(response.text).items())[:4])}"

        out = [
            run_probe(self, "calendar BSL-NBE 31 days", lambda: calendar("BSL", "NBE")),
            run_probe(self, "calendar SXB-TUN 31 days", lambda: calendar("SXB", "TUN")),
        ]
        for o, d in (("BSL", "NBE"), ("SXB", "TUN")):
            for offset in (0, 1, 2):
                day = start + timedelta(days=offset)
                out.append(run_probe(self, f"page {o}-{d} {day}", lambda o=o, d=d, day=day: page(o, d, day)))
        return out
