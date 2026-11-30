"""Kiwi.com: the public GraphQL endpoint its website calls. No login, no key, no cookie.

One request answers for several origins, several destinations and a date range at once, with flight
numbers and times. Without a destination it answers "anywhere". Connecting itineraries may combine
airlines that do not cooperate: Kiwi sells those with its own guarantee, we mark them as separate tickets.

An answer never had more than 50 rows (seen live 2026-11-30), cheapest first, so an answer of 50 is
treated as cut off: it proves nothing about what is missing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from ..http import SourceError
from ..models import Fare
from .base import Discovery, ProbeResult, Source, run_probe

URL = "https://api.skypicker.com/umbrella/v2/graphql?featureName=SearchOneWayItinerariesQuery"
PAGE = 50
QUERY = """query SearchOneWayItinerariesQuery($search: SearchOnewayInput, $filter: ItinerariesFilterInput, $options: ItinerariesOptionsInput) {
  onewayItineraries(search: $search, filter: $filter, options: $options) {
    __typename
    ... on AppError { error: message }
    ... on Itineraries {
      metadata { itinerariesCount hasMorePending }
      itineraries {
        __typename
        ... on ItineraryOneWay {
          priceEur { amount }
          bagsInfo { includedCheckedBags includedHandBags includedPersonalItem }
          sector {
            sectorSegments {
              guarantee
              segment {
                code
                type
                carrier { code }
                source { localTime station { code } }
                destination { localTime station { code } }
              }
            }
          }
        }
      }
    }
  }
}"""


@dataclass
class Answer:
    fares: list[Fare] = field(default_factory=list)
    complete: bool = True


def booking_url(origin: str, dest: str, day: date) -> str:
    """Kiwi's own deep link: forwards to the search result of that day. (Its booking links expire.)"""
    return "https://www.kiwi.com/deep?" + urlencode({"from": origin, "to": dest, "departure": day.isoformat(), "lang": "en"})


def bag_text(info: dict[str, Any] | None) -> str:
    info = info or {}
    if info.get("includedCheckedBags"):
        return "checked bag included"
    if info.get("includedHandBags"):
        return "cabin bag included"
    return "personal item only" if info.get("includedPersonalItem") else "check bag rules"


def parse(payload: dict[str, Any]) -> Answer:
    if payload.get("errors"):
        raise SourceError(f"kiwi: {payload['errors'][0].get('message', 'error')}")
    data = payload["data"]["onewayItineraries"]
    if data.get("__typename") == "AppError":
        raise SourceError(f"kiwi: {data.get('error')}")
    rows = data["itineraries"]
    out = [f for f in (_fare(row) for row in rows) if f]
    return Answer(out, complete=len(rows) < PAGE and not data["metadata"].get("hasMorePending"))


def _fare(row: dict[str, Any]) -> Fare | None:
    parts = row["sector"]["sectorSegments"]
    segments = [p["segment"] for p in parts]
    price = Decimal(str((row.get("priceEur") or {}).get("amount") or 0))
    if not segments or price <= 0 or any(s.get("type") not in ("FLIGHT", None) for s in segments):
        return None
    first, last = segments[0], segments[-1]
    dep, arr = (datetime.fromisoformat(x) for x in (first["source"]["localTime"], last["destination"]["localTime"]))
    origin, dest = first["source"]["station"]["code"], last["destination"]["station"]["code"]
    carriers = [s["carrier"]["code"] for s in segments]
    number = "+".join(f"{c}{s['code']}" for c, s in zip(carriers, segments, strict=True))
    return Fare(
        origin=origin,
        dest=dest,
        dep_date=dep.date(),
        dep_time=dep.time(),
        arr_date=arr.date(),
        arr_time=arr.time(),
        carrier=carriers[0],
        flight_no=number,
        stops=len(segments) - 1,
        via=[s["destination"]["station"]["code"] for s in segments[:-1]],
        separate_tickets=len(segments) > 1 and (len(set(carriers)) > 1 or any(p.get("guarantee") for p in parts)),
        price_eur=price,
        bag_label=bag_text(row.get("bagsInfo")),
        source=KiwiSource.name,
        slot=number,
        booking_url=booking_url(origin, dest, dep.date()),
    )


class KiwiSource(Source):
    name = "kiwi"

    def search(
        self,
        origins: list[str],
        dests: list[str] | None,
        date_from: date,
        date_to: date,
        *,
        not_before: time | None = None,
        max_stops: int = 0,
        max_price: Decimal | None = None,
    ) -> Answer:
        """One request. `dests=None` means anywhere (then one itinerary per destination comes back)."""
        station = lambda codes: {"ids": [f"Station:airport:{c}" for c in codes]}  # noqa: E731
        itinerary: dict[str, Any] = {
            "source": station(origins),
            "outboundDepartureDate": {
                "start": datetime.combine(date_from, not_before or time()).isoformat(),
                "end": datetime.combine(date_to, time(23, 59, 59)).isoformat(),
            },
        }
        if dests is not None:
            itinerary["destination"] = station(dests)
        wanted: dict[str, Any] = {"maxStopsCount": max_stops, "transportTypes": ["FLIGHT"], "contentProviders": ["KIWI"], "limit": 100}
        if max_price is not None:
            wanted["price"] = {"end": int(max_price)}
        variables = {
            "search": {
                "itinerary": itinerary,
                "passengers": {"adults": 1, "children": 0, "infants": 0, "adultsHoldBags": [0], "adultsHandBags": [0]},
                "cabinClass": {"cabinClass": "ECONOMY", "applyMixedClasses": False},
            },
            "filter": wanted,
            "options": {"sortBy": "PRICE", "currency": "eur", "locale": "en", "market": "de", "partner": "skypicker"},
        }
        response = self.http.request("POST", URL, json={"query": QUERY, "variables": variables})
        if response.status_code != 200:
            raise SourceError(f"HTTP {response.status_code} from kiwi")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError("non-JSON answer from kiwi") from exc
        return parse(payload)

    def search_split(self, origins: list[str], dests: list[str], date_from: date, date_to: date, max_splits: int = 2) -> Answer:
        """Direct flights; a cut-off answer is asked again in two halves."""
        answer = self.search(origins, dests, date_from, date_to)
        if answer.complete or max_splits <= 0 or date_to <= date_from:
            return answer
        middle = date_from + (date_to - date_from) // 2
        a = self.search_split(origins, dests, date_from, middle, max_splits - 1)
        b = self.search_split(origins, dests, middle + timedelta(days=1), date_to, max_splits - 1)
        return Answer([*answer.fares, *a.fares, *b.fares], a.complete and b.complete)

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        """Cheapest direct flight per day."""
        out: list[Fare] = []
        start = date_from
        while start <= date_to:
            end = min(date_to, start + timedelta(days=30))
            out += self.search_split([origin], [dest], start, end).fares
            start = end + timedelta(days=1)
        best: dict[date, Fare] = {}
        for f in sorted(out, key=lambda f: f.price_eur):
            best.setdefault(f.dep_date, f)
        return [best[d] for d in sorted(best)]

    def discover_routes(self, origin: str) -> Discovery:
        """Not needed: the searches cover every destination by themselves."""
        return Discovery()

    def probe(self, today: date) -> list[ProbeResult]:
        start = today + timedelta(days=45)
        friday = start + timedelta(days=(4 - start.weekday()) % 7)

        def summary(answer: Answer) -> str:
            if not answer.fares:
                raise ValueError("no itineraries")
            routes = {(f.origin, f.dest) for f in answer.fares}
            return f"{len(answer.fares)} itineraries, {len(routes)} routes, cheapest €{min(f.price_eur for f in answer.fares)}"

        return [
            run_probe(self, "Tunisia direct, 14 days", lambda: summary(self.search(["BSL", "SXB", "FRA"], ["TUN", "NBE", "MIR"], start, start + timedelta(days=13)))),
            run_probe(
                self, f"anywhere from BSL {friday} after 18:00",
                lambda: summary(self.search(["BSL"], None, friday, friday, not_before=time(18), max_stops=2, max_price=Decimal(80))),
            ),
        ]  # fmt: skip
