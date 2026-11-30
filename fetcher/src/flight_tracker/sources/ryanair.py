"""Ryanair public fare-finder endpoints (www.ryanair.com/api/farfnd/v4), no key needed.

- cheapestPerDay: one call = one route and month, but only the cheapest flight of each day.
- oneWayFares for a single day: one call = ALL destinations of an origin, with a departure-time
  filter. This is how "after work" flights are found.
- roundTripFares: one call = ALL destinations of an origin; used for the return legs.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from ..bags import bag_label
from ..fx import Fx
from ..http import CircuitBreaker, PoliteClient
from ..models import Fare, Route, Station
from .base import Discovery, ProbeResult, Source, month_end, months_between, run_probe

BASE = "https://www.ryanair.com/api/farfnd/v4"
ROUTES = "https://www.ryanair.com/api/views/locate/searchWidget/routes/en/airport"


def booking_url(origin: str, dest: str, day: date) -> str:
    return (
        "https://www.ryanair.com/gb/en/trip/flights/select?adults=1&teens=0&children=0&infants=0"
        f"&dateOut={day}&isConnectedFlight=false&isReturn=false&discount=0"
        f"&originIata={origin}&destinationIata={dest}"
    )


class RyanairSource(Source):
    name = "ryanair"

    def __init__(self, http: PoliteClient, breaker: CircuitBreaker, fx: Fx | None = None) -> None:
        super().__init__(http, breaker)
        self.fx = fx or Fx()

    # --- parsing ---------------------------------------------------------------------------------

    def _fare(self, origin: str, dest: str, raw: dict[str, Any]) -> Fare | None:
        price, departs = raw.get("price"), raw.get("departureDate")
        if not price or not departs or raw.get("soldOut") or raw.get("unavailable"):
            return None
        amount = Decimal(str(price["value"]))
        eur = self.fx.to_eur(amount, price["currencyCode"])
        if eur is None or eur <= 0:
            return None
        dep = datetime.fromisoformat(departs)
        arr = datetime.fromisoformat(raw["arrivalDate"]) if raw.get("arrivalDate") else None
        number = raw.get("flightNumber") or ""
        return Fare(
            origin=origin,
            dest=dest,
            dep_date=dep.date(),
            dep_time=dep.time(),
            arr_date=arr.date() if arr else None,
            arr_time=arr.time() if arr else None,
            carrier="FR",
            flight_no=number,
            price_eur=eur,
            price_orig=amount,
            currency_orig=price["currencyCode"],
            bag_label=bag_label("FR"),
            source=self.name,
            slot=f"@{dep:%H%M}",
            booking_url=booking_url(origin, dest, dep.date()),
        )

    def parse_cheapest_per_day(self, origin: str, dest: str, payload: dict[str, Any]) -> list[Fare]:
        fares = (self._fare(origin, dest, f) for f in payload.get("outbound", {}).get("fares", []))
        return [f for f in fares if f]

    def _parse_leg(self, leg: dict[str, Any]) -> Fare | None:
        return self._fare(leg["departureAirport"]["iataCode"], leg["arrivalAirport"]["iataCode"], leg)

    # --- requests --------------------------------------------------------------------------------

    def _paged(self, endpoint: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        params = {"currency": "EUR", "market": "en-gb", "adultPaxCount": 1, **params}
        out: list[dict[str, Any]] = []
        for _ in range(4):
            data = self.http.get_json(f"{BASE}/{endpoint}", params)
            page = data.get("fares") or []
            out += page
            if not data.get("nextPage") or not page:
                break
            params = {**params, "offset": len(out)}
        return out

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        out: list[Fare] = []
        for month in months_between(date_from, date_to):
            data = self.http.get_json(
                f"{BASE}/oneWayFares/{origin}/{dest}/cheapestPerDay",
                {"outboundMonthOfDate": month.isoformat(), "currency": "EUR"},
            )
            out += [f for f in self.parse_cheapest_per_day(origin, dest, data) if date_from <= f.dep_date <= date_to]
        return out

    def fetch_day(self, origin: str, day: date, dep_from: time | None = None) -> list[Fare]:
        """Cheapest flight to every destination on one day, optionally departing at/after `dep_from`."""
        params: dict[str, Any] = {
            "departureAirportIataCode": origin,
            "outboundDepartureDateFrom": day.isoformat(),
            "outboundDepartureDateTo": day.isoformat(),
        }
        if dep_from:
            params |= {"outboundDepartureTimeFrom": f"{dep_from:%H:%M}", "outboundDepartureTimeTo": "23:59"}
        fares = (self._parse_leg(x["outbound"]) for x in self._paged("oneWayFares", params))
        return [f for f in fares if f]

    def fetch_returns(self, home: str, day: date, lookback_days: int = 6) -> list[Fare]:
        """Cheapest flight back to `home` from every destination on one day."""
        rows = self._paged(
            "roundTripFares",
            {
                "departureAirportIataCode": home,
                "outboundDepartureDateFrom": (day - timedelta(days=lookback_days)).isoformat(),
                "outboundDepartureDateTo": day.isoformat(),
                "inboundDepartureDateFrom": day.isoformat(),
                "inboundDepartureDateTo": day.isoformat(),
                "durationFrom": 0,
                "durationTo": lookback_days,
            },
        )
        fares = (self._parse_leg(x["inbound"]) for x in rows)
        return [f for f in fares if f]

    def fetch_hub_pairs(self, hub: str, out_from: date, out_to: date, in_from: date, in_to: date, max_price: Decimal) -> list[Fare]:
        """hub -> X and X -> hub legs of the cheapest pairs; returns leave X by 18:00 to connect at the hub."""
        rows = self._paged(
            "roundTripFares",
            {
                "departureAirportIataCode": hub,
                "outboundDepartureDateFrom": out_from.isoformat(),
                "outboundDepartureDateTo": out_to.isoformat(),
                "inboundDepartureDateFrom": in_from.isoformat(),
                "inboundDepartureDateTo": in_to.isoformat(),
                "inboundDepartureTimeFrom": "00:00",
                "inboundDepartureTimeTo": "18:00",
                "durationFrom": 1,
                "durationTo": max(1, (in_to - out_from).days),
                "priceValueTo": int(max_price),
            },
        )
        fares = [self._parse_leg(x[k]) for x in rows for k in ("outbound", "inbound")]
        return [f for f in fares if f]

    def discover_routes(self, origin: str) -> Discovery:
        response = self.http.request("GET", f"{ROUTES}/{origin}")
        if response.status_code == 404:  # Ryanair does not serve this airport
            return Discovery()
        found = Discovery()
        for row in response.json():
            a = row["arrivalAirport"]
            found.routes.append(Route(origin=origin, dest=a["code"], source=self.name, carrier="FR"))
            found.stations.append(
                Station(
                    iata=a["code"],
                    name=a["name"],
                    city=a["city"]["name"],
                    country=a["country"]["name"],
                    country_code=a["country"]["code"].upper(),
                    lat=a["coordinates"]["latitude"],
                    lon=a["coordinates"]["longitude"],
                )
            )
        return found

    def probe(self, today: date) -> list[ProbeResult]:
        month = (today.replace(day=1) + timedelta(days=64)).replace(day=1)
        friday = month + timedelta(days=(4 - month.weekday()) % 7)

        def summary(fares: list[Fare]) -> str:
            if not fares:
                raise ValueError("no fares")
            return f"{len(fares)} fares, cheapest €{min(f.price_eur for f in fares)}"

        return [
            run_probe(self, f"cheapestPerDay FKB-STN {month:%Y-%m}", lambda: summary(self.fetch_oneway("FKB", "STN", month, month_end(month)))),
            run_probe(self, f"cheapestPerDay BSL-ZAG {month:%Y-%m}", lambda: summary(self.fetch_oneway("BSL", "ZAG", month, month_end(month)))),
            run_probe(self, f"oneWayFares FKB {friday} after 18:15", lambda: summary(self.fetch_day("FKB", friday, time(18, 15)))),
            run_probe(
                self, f"roundTripFares to FKB {friday + timedelta(days=2)}", lambda: summary(self.fetch_returns("FKB", friday + timedelta(days=2)))
            ),
            run_probe(self, "routes FKB", lambda: f"{len(self.discover_routes('FKB').routes)} routes"),
        ]
