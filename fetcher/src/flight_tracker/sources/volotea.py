"""Volotea: the static price files its own calendar loads (json.volotea.com, plain S3, no key).

One file per pair, named in alphabetical order (AGP-SXB, not SXB-AGP), holds BOTH directions for the whole published season, with flight numbers, times
and seats. The public price is fare type R including fee ("PriceWithFee"): its minimum equals the
"from" price the site advertises (checked 2026-11-30). S and SP need the paid Megavolotea plan.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from ..bags import bag_label
from ..fx import Fx
from ..http import CircuitBreaker, NotFound, NotServed, PoliteClient, SourceError
from ..models import Fare, Route, Station
from .base import Discovery, ProbeResult, Source, run_probe

BASE = "https://json.volotea.com/dist"


def booking_url(origin: str, dest: str, day: date) -> str:
    return "https://www.volotea.com/en/"  # no stable deep link known; route and date are in the app


class VoloteaSource(Source):
    name = "volotea"

    def __init__(self, http: PoliteClient, breaker: CircuitBreaker, fx: Fx | None = None) -> None:
        super().__init__(http, breaker)
        self.fx = fx or Fx()
        self._stations: dict[str, Any] | None = None

    def parse_schedule(self, origin: str, dest: str, rows: list[dict[str, Any]]) -> list[Fare]:
        out = []
        for row in rows:
            if row.get("ConnectionInformation") or not row.get("AvailableSeats"):
                continue
            public = next((p for p in row.get("Prices") or [] if p.get("FareType") == "R"), None)
            if public is None:
                continue
            amount = Decimal(str(public["PriceWithFee"]))
            eur = self.fx.to_eur(amount, public["Currency"])
            if eur is None or eur <= 0:
                continue
            dep, arr = (datetime.strptime(row[k], "%Y%m%d%H%M") for k in ("Departure", "Arrival"))
            out.append(
                Fare(
                    origin=origin, dest=dest, dep_date=dep.date(), dep_time=dep.time(), arr_date=arr.date(), arr_time=arr.time(),
                    carrier="V7", flight_no=f"V7{row['FlightNumber']}", price_eur=eur, price_orig=amount, currency_orig=public["Currency"],
                    bag_label=bag_label("V7"), source=self.name, slot=f"@{dep:%H%M}", booking_url=booking_url(origin, dest, dep.date()),
                )
            )  # fmt: skip
        return out

    def fetch_pair(self, origin: str, dest: str) -> tuple[list[Fare], list[Fare]]:
        """Both directions, all published dates, in one request."""
        name = "-".join(sorted((origin, dest)))
        try:
            data = self.http.get_json(f"{BASE}/schedule/{name}_schedule.json")
        except NotFound as exc:
            raise NotServed(f"volotea has no schedule file {name}") from exc
        if f"{origin}-{dest}" not in data and f"{dest}-{origin}" not in data:
            raise SourceError(f"schedule file without {origin}-{dest}")
        return (
            self.parse_schedule(origin, dest, data.get(f"{origin}-{dest}") or []),
            self.parse_schedule(dest, origin, data.get(f"{dest}-{origin}") or []),
        )

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        return [f for f in self.fetch_pair(origin, dest)[0] if date_from <= f.dep_date <= date_to]

    def _network(self) -> dict[str, Any]:
        if self._stations is None:
            self._stations = self.http.get_json(f"{BASE}/stations/stations.json")
        return self._stations

    def discover_routes(self, origin: str) -> Discovery:
        network = self._network()
        found = Discovery()
        for dest, market in ((network.get(origin) or {}).get("Markets") or {}).items():
            station = network.get(dest)
            if not market.get("Enabled") or market.get("IsConnectionMarket") or not station:
                continue
            name = ((station.get("Culture") or {}).get("en-GB") or {}).get("Name") or dest
            found.routes.append(Route(origin=origin, dest=dest, source=self.name, carrier="V7"))
            found.stations.append(
                Station(
                    iata=dest, name=name, city=name, country=station["Country"], country_code=station["Country"],
                    lat=station["Lat"], lon=station["Long"],
                )
            )  # fmt: skip
        return found

    def probe(self, today: date) -> list[ProbeResult]:
        def schedule() -> str:
            out, back = self.fetch_pair("SXB", "TLS")
            soon = [f for f in out if f.dep_date <= today + timedelta(days=120)]
            if not out or not back:
                raise ValueError("empty schedule")
            return f"{len(out)} out, {len(back)} back, cheapest €{min(f.price_eur for f in soon or out)}"

        return [run_probe(self, "schedule SXB-TLS (both directions)", schedule)]
