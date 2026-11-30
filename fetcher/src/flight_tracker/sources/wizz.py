"""Wizz Air via Flywizz' transport: un-gated `timetableV2` and `asset/map` only.

Full availability search is behind a bot gate and is deliberately not used. Fares come in the
departure station's currency (CHF from Basel), so they are converted with ECB rates. The timetable
has no arrival times; they are estimated from the distance and flagged as such.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import httpx
from flywizz import BotGateError, TimetableSearch, ValidationError, WizzairException, WizzairTransport
from flywizz.wire import serialize_timetable

from ..bags import bag_label
from ..fx import Fx
from ..geo import estimate_arrival
from ..http import CircuitBreaker, PoliteClient, SourceBlocked, SourceError
from ..models import AirportInfo, Fare, Route, Station
from .base import Discovery, ProbeResult, Source, month_end, run_probe

MAX_WINDOW_DAYS = 31  # 42 worked, 69 was rejected (InvalidTimeDateRange)


def booking_url(origin: str, dest: str, day: date) -> str:
    return f"https://www.wizzair.com/en-gb/booking/select-flight/{origin}/{dest}/{day}/null/1/0/0/null"


class WizzSource(Source):
    name = "wizz"

    def __init__(
        self,
        http: PoliteClient,
        breaker: CircuitBreaker,
        fx: Fx | None = None,
        airports: dict[str, AirportInfo] | None = None,
        api_version: str | None = None,
    ) -> None:
        super().__init__(http, breaker)
        self.fx = fx or Fx()
        self.airports = airports or {}
        self.http.client.headers.update(
            {"Accept": "application/json, text/plain, */*", "Origin": "https://www.wizzair.com", "Referer": "https://www.wizzair.com/en-gb"}
        )
        self.transport = WizzairTransport(client=self.http.client, api_version=api_version)
        self._map: dict[str, Any] | None = None

    def _call(self, fn, *args) -> Any:
        try:
            return fn(*args)
        except BotGateError as exc:
            raise SourceBlocked(str(exc)) from exc
        except ValidationError:
            raise
        except (WizzairException, httpx.HTTPError) as exc:
            raise SourceError(str(exc)) from exc

    def _parse(self, rows: list[dict[str, Any]]) -> list[Fare]:
        out = []
        for row in rows:
            price = row.get("price") or {}
            amount = Decimal(str(price.get("amount") or 0))
            if amount <= 0 or row.get("priceType") not in ("price", None):
                continue  # sold out, or price must be checked in the booking flow
            departures = row.get("departureDates") or []
            cheapest = next((d["date"] for d in departures if d.get("isCheapestOfTheDay")), row["departureDate"])
            dep = datetime.fromisoformat(cheapest)
            origin, dest = row["departureStation"], row["arrivalStation"]
            eur = self.fx.to_eur(amount, price["currencyCode"])
            if eur is None or eur <= 0:
                continue
            a, b = self.airports.get(origin), self.airports.get(dest)
            arrival = estimate_arrival(dep.date(), dep.time(), a, b) if a and b else None
            out.append(
                Fare(
                    origin=origin,
                    dest=dest,
                    dep_date=dep.date(),
                    dep_time=dep.time(),
                    arr_date=arrival[0] if arrival else None,
                    arr_time=arrival[1] if arrival else None,
                    arr_estimated=arrival is not None,
                    carrier="W6",
                    price_eur=eur,
                    price_orig=amount,
                    currency_orig=price["currencyCode"],
                    bag_label=bag_label("W6"),
                    source=self.name,
                    slot=f"@{dep:%H%M}",
                    booking_url=booking_url(origin, dest, dep.date()),
                    only_flight=len(departures) == 1,
                )
            )
        return out

    def fetch_pair(self, origin: str, dest: str, date_from: date, date_to: date) -> tuple[list[Fare], list[Fare]]:
        """Both directions in one request."""
        start, end = datetime.combine(date_from, time()), datetime.combine(date_to, time())
        query = TimetableSearch(origin=origin, destination=dest, date_from=start, date_to=end, return_date_from=start, return_date_to=end)
        try:
            data = self._call(self.transport.post_json, "search/timetableV2", serialize_timetable(query))
        except ValidationError as exc:
            if any("Date" in c for c in exc.codes):  # beyond the published schedule
                return [], []
            raise SourceError(str(exc)) from exc
        return self._parse(data.get("outboundFlights") or []), self._parse(data.get("returnFlights") or [])

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        out: list[Fare] = []
        start = date_from
        while start <= date_to:
            end = min(date_to, start + timedelta(days=MAX_WINDOW_DAYS - 1))
            out += self.fetch_pair(origin, dest, start, end)[0]
            start = end + timedelta(days=1)
        return out

    def _network(self) -> dict[str, Any]:
        if self._map is None:
            self._map = self._call(self.transport.get_json, "asset/map", {"languageCode": "en-gb"})
        return self._map

    def discover_routes(self, origin: str) -> Discovery:
        cities = {c["iata"]: c for c in self._network().get("cities", [])}
        found = Discovery()
        for conn in (cities.get(origin) or {}).get("connections", []):
            dest = cities.get(conn["iata"])
            if not conn.get("isDirectFlight") or dest is None or dest.get("isFakeStation"):
                continue
            found.routes.append(Route(origin=origin, dest=dest["iata"], source=self.name, carrier="W6"))
            found.stations.append(
                Station(
                    iata=dest["iata"],
                    name=dest["shortName"],
                    city=dest["shortName"],
                    country=dest["countryName"],
                    country_code=dest["countryCode"],
                    lat=dest["latitude"],
                    lon=dest["longitude"],
                )
            )
        return found

    def probe(self, today: date) -> list[ProbeResult]:
        month = (today.replace(day=1) + timedelta(days=64)).replace(day=1)

        def timetable() -> str:
            out, back = self.fetch_pair("BSL", "BUD", month, month_end(month))
            if not out or not back:
                raise ValueError(f"empty timetable ({len(out)} out, {len(back)} back)")
            return f"{len(out)} out, {len(back)} back, cheapest €{min(f.price_eur for f in out)} (from {out[0].currency_orig})"

        return [
            run_probe(self, f"timetable BSL-BUD {month:%Y-%m}", timetable),
            run_probe(self, "asset/map routes BSL", lambda: f"{len(self.discover_routes('BSL').routes)} routes"),
        ]
