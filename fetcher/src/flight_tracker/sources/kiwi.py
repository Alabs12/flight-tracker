"""Kiwi.com: the public GraphQL endpoint its website calls. No login, no key, no cookie.

One request answers for several origins, several destinations and a date range at once, with flight
numbers and times. Without a destination it answers "anywhere". Connecting itineraries may combine
airlines that do not cooperate: Kiwi sells those with its own guarantee, we mark them as separate tickets.

An answer never had more than 50 rows (seen live 2026-11-30), cheapest first, so an answer of 50 is
treated as cut off: it proves nothing about what is missing.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any
from urllib.parse import urlencode

from ..deals import overnight
from ..http import SourceError
from ..models import Fare, Offer, Station
from .base import Discovery, ProbeResult, Source, run_probe

ENDPOINT = "https://api.skypicker.com/umbrella/v2/graphql?featureName="
URL = ENDPOINT + "SearchOneWayItinerariesQuery"
RETURN_URL = ENDPOINT + "SearchReturnItinerariesQuery"
SWEEP_URL = ENDPOINT + "SearchReturnOnePerCityItinerariesQuery"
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
            duration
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

_SECTOR = """{ duration sectorSegments { guarantee segment { code type carrier { code }
      source { localTime station { code } } destination { localTime station { code } } } } }"""
RETURN_QUERY = (
    """query SearchReturnItinerariesQuery($search: SearchReturnInput, $filter: ItinerariesFilterInput, $options: ItinerariesOptionsInput) {
  returnItineraries(search: $search, filter: $filter, options: $options) {
    __typename
    ... on AppError { error: message }
    ... on Itineraries {
      metadata { itinerariesCount hasMorePending }
      itineraries {
        __typename
        ... on ItineraryReturn {
          priceEur { amount }
          bagsInfo { includedCheckedBags includedHandBags includedPersonalItem }
          outbound """
    + _SECTOR
    + " inbound "
    + _SECTOR
    + """
        }
      }
    }
  }
}"""
)
# One row per city, without flights: what the website's "Anywhere" shows.
SWEEP_QUERY = """query SearchReturnOnePerCityItinerariesQuery($search: SearchReturnInput, $filter: ItinerariesFilterInput, $options: ItinerariesOptionsInput) {
  returnOnePerCityItineraries(search: $search, filter: $filter, options: $options) {
    __typename
    ... on AppError { error: message }
    ... on OnePerCityItineraries {
      itineraries {
        ... on ReturnOnePerCityItinerary {
          priceEur { amount }
          nightsCount
          departureDate
          returnDate
          source { station { code } }
          destination { station { code name gps { lat lng } city { name } country { code name } } }
        }
      }
    }
  }
}"""


@dataclass
class Sweep:
    offers: list[Offer] = field(default_factory=list)
    stations: list[Station] = field(default_factory=list)


@dataclass
class Answer:
    fares: list[Fare] = field(default_factory=list)
    complete: bool = True


def booking_url(origin: str, dest: str, day: date, back: date | None = None) -> str:
    """Kiwi's own deep link: forwards to the search result of that day. (Its booking links expire.)"""
    query = {"from": origin, "to": dest, "departure": day.isoformat(), **({"return": back.isoformat()} if back else {}), "lang": "en"}
    return "https://www.kiwi.com/deep?" + urlencode(query)


def bag_text(info: dict[str, Any] | None) -> str:
    info = info or {}
    if info.get("includedCheckedBags"):
        return "checked bag included"
    if info.get("includedHandBags"):
        return "cabin bag included"
    return "personal item only" if info.get("includedPersonalItem") else "check bag rules"


def _data(payload: dict[str, Any], name: str) -> dict[str, Any]:
    if payload.get("errors"):
        raise SourceError(f"kiwi: {payload['errors'][0].get('message', 'error')}")
    data = payload["data"][name]
    if data.get("__typename") == "AppError":
        raise SourceError(f"kiwi: {data.get('error')}")
    return data


def parse(payload: dict[str, Any]) -> Answer:
    data = _data(payload, "onewayItineraries")
    rows = data["itineraries"]
    out = [f for f in (_fare(row) for row in rows) if f]
    return Answer(out, complete=len(rows) < PAGE and not data["metadata"].get("hasMorePending"))


def parse_returns(payload: dict[str, Any]) -> list[tuple[Fare, Fare]]:
    """(out, back) per return ticket, cheapest first."""
    found = []
    for row in _data(payload, "returnItineraries")["itineraries"]:
        price = Decimal(str((row.get("priceEur") or {}).get("amount") or 0))
        out, back = _sector(row["outbound"]), _sector(row["inbound"])
        if price <= 0 or out is None or back is None:
            continue
        half = (price / 2).quantize(Decimal("0.01"))
        signature = f"{out['flight_no']}@{out['dep_date']}T{out['dep_time']}|{back['flight_no']}@{back['dep_date']}T{back['dep_time']}"
        bundle = hashlib.sha256(signature.encode()).hexdigest()[:16]
        common: dict[str, Any] = {
            "bag_label": bag_text(row.get("bagsInfo")), "source": KiwiSource.name, "slot": f"b:{bundle}", "bundle": bundle,
            "booking_url": booking_url(out["origin"], out["dest"], out["dep_date"], back["dep_date"]),
        }  # fmt: skip
        found.append((Fare(**out, **common, price_eur=half), Fare(**back, **common, price_eur=price - half)))
    return found


def parse_sweep(payload: dict[str, Any], task_key: str, max_stops: int) -> Sweep:
    sweep = Sweep()
    for row in _data(payload, "returnOnePerCityItineraries")["itineraries"]:
        price = Decimal(str((row.get("priceEur") or {}).get("amount") or 0))
        station = row["destination"]["station"]
        if price <= 0 or not row.get("departureDate") or not row.get("returnDate"):
            continue
        out, back = datetime.fromisoformat(row["departureDate"]), datetime.fromisoformat(row["returnDate"])
        sweep.offers.append(
            Offer(
                task_key=task_key, origin=row["source"]["station"]["code"], dest=station["code"], dep_date=out.date(), dep_time=out.time(),
                ret_date=back.date(), ret_time=back.time(), nights=(back.date() - out.date()).days, price_eur=price, max_stops=max_stops,
            )
        )  # fmt: skip
        gps, country = station.get("gps") or {}, station.get("country") or {}
        if gps.get("lat") is not None and country.get("code"):
            sweep.stations.append(
                Station(
                    iata=station["code"], name=station.get("name") or station["code"], city=(station.get("city") or {}).get("name") or station["code"],
                    country=country.get("name") or country["code"], country_code=country["code"], lat=gps["lat"], lon=gps["lng"],
                )
            )  # fmt: skip
    return sweep


def _sector(sector: dict[str, Any]) -> dict[str, Any] | None:
    """The Fare fields of one direction. None for trains and buses."""
    parts = sector["sectorSegments"]
    segments = [p["segment"] for p in parts]
    if not segments or any(s.get("type") not in ("FLIGHT", None) for s in segments):
        return None
    times = [(datetime.fromisoformat(s["source"]["localTime"]), datetime.fromisoformat(s["destination"]["localTime"])) for s in segments]
    carriers = [s["carrier"]["code"] for s in segments]
    dep, arr = times[0][0], times[-1][1]
    return {
        "origin": segments[0]["source"]["station"]["code"],
        "dest": segments[-1]["destination"]["station"]["code"],
        "dep_date": dep.date(),
        "dep_time": dep.time(),
        "arr_date": arr.date(),
        "arr_time": arr.time(),
        "carrier": carriers[0],
        "flight_no": "+".join(f"{c}{s['code']}" for c, s in zip(carriers, segments, strict=True)),
        "stops": len(segments) - 1,
        "via": [s["destination"]["station"]["code"] for s in segments[:-1]],
        "separate_tickets": any(p.get("guarantee") for p in parts),
        "duration_min": round(sector["duration"] / 60) if sector.get("duration") else None,
        "overnight_layover": any(overnight(a[1], b[0]) for a, b in pairwise(times)),
    }


def _fare(row: dict[str, Any]) -> Fare | None:
    price = Decimal(str((row.get("priceEur") or {}).get("amount") or 0))
    parts = row["sector"]["sectorSegments"]
    fields = _sector(row["sector"])
    if fields is None or price <= 0:
        return None
    carriers = {p["segment"]["carrier"]["code"] for p in parts}
    fields["separate_tickets"] = len(parts) > 1 and (len(carriers) > 1 or any(p.get("guarantee") for p in parts))
    return Fare(
        **fields, price_eur=price, bag_label=bag_text(row.get("bagsInfo")), source=KiwiSource.name, slot=fields["flight_no"],
        booking_url=booking_url(fields["origin"], fields["dest"], fields["dep_date"]),
    )  # fmt: skip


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
        return parse(self._ask(URL, QUERY, itinerary, wanted))

    def _ask(self, url: str, query: str, itinerary: dict[str, Any], wanted: dict[str, Any]) -> dict[str, Any]:
        variables = {
            "search": {
                "itinerary": itinerary,
                "passengers": {"adults": 1, "children": 0, "infants": 0, "adultsHoldBags": [0], "adultsHandBags": [0]},
                "cabinClass": {"cabinClass": "ECONOMY", "applyMixedClasses": False},
            },
            "filter": wanted,
            "options": {"sortBy": "PRICE", "currency": "eur", "locale": "en", "market": "de", "partner": "skypicker"},
        }
        response = self.http.request("POST", url, json={"query": query, "variables": variables})
        if response.status_code != 200:
            raise SourceError(f"HTTP {response.status_code} from kiwi")
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError("non-JSON answer from kiwi") from exc

    @staticmethod
    def _return_itinerary(origins: list[str], dests: list[str] | None, first: date, last: date, nights: tuple[int, int]) -> dict[str, Any]:
        itinerary: dict[str, Any] = {
            "source": {"ids": [f"Station:airport:{c}" for c in origins]},
            "outboundDepartureDate": {"start": f"{first}T00:00:00", "end": f"{last}T23:59:59"},
            "nightsCount": {"start": nights[0], "end": nights[1]},
        }
        if dests is not None:
            itinerary["destination"] = {"ids": [f"Station:airport:{c}" for c in dests]}
        return itinerary

    def sweep(
        self, task_key: str, origins: list[str], dests: list[str] | None, first: date, last: date, nights: tuple[int, int], max_stops: int
    ) -> Sweep:
        """One request: the cheapest return trip per city (at most 80). `dests=None` = the cities Kiwi finds most interesting."""
        wanted = {
            "maxStopsCount": max_stops, "transportTypes": ["FLIGHT"], "contentProviders": ["KIWI"], "limit": 100,
            "allowChangeInboundSource": False, "allowChangeInboundDestination": False,
        }  # fmt: skip
        payload = self._ask(SWEEP_URL, SWEEP_QUERY, self._return_itinerary(origins, dests, first, last, nights), wanted)
        return parse_sweep(payload, task_key, max_stops)

    def returns(self, origins: list[str], dest: str, first: date, last: date, nights: tuple[int, int], max_stops: int) -> list[tuple[Fare, Fare]]:
        """One request: return tickets with all their flights, cheapest first."""
        wanted = {
            "maxStopsCount": max_stops, "transportTypes": ["FLIGHT"], "contentProviders": ["KIWI"], "limit": 30,
            "allowChangeInboundSource": False, "allowChangeInboundDestination": False,
        }  # fmt: skip
        return parse_returns(self._ask(RETURN_URL, RETURN_QUERY, self._return_itinerary(origins, [dest], first, last, nights), wanted))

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

        def world(sweep: Sweep) -> str:
            if not sweep.offers:
                raise ValueError("no offers")
            return ", ".join(f"{o.dest} €{o.price_eur}" for o in sweep.offers)

        return [
            run_probe(self, "Tunisia direct, 14 days", lambda: summary(self.search(["BSL", "SXB", "FRA"], ["TUN", "NBE", "MIR"], start, start + timedelta(days=13)))),
            run_probe(
                self, f"anywhere from BSL {friday} after 18:00",
                lambda: summary(self.search(["BSL"], None, friday, friday, not_before=time(18), max_stops=2, max_price=Decimal(80))),
            ),
            run_probe(self, "sweep to JFK, BKK, DXB, 7 to 9 nights", lambda: world(self.sweep("probe", ["BSL"], ["JFK", "BKK", "DXB"], start, start + timedelta(days=6), (7, 9), 2))),
        ]  # fmt: skip
