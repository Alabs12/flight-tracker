"""Tunisair: the month calendar behind flights.tunisair.com (plain GET, no login).

One request = one route, one direction, one month: price per day, no times and no flight numbers. The
calendar is a cache filled by other people's searches, so a missing day proves nothing and nothing is
retired because of it. From Tunisia prices are in dinars; the ECB has no dinar rate, so a fixed one
is used (fx.py).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from ..bags import bag_label
from ..fx import Fx
from ..http import CircuitBreaker, PoliteClient
from ..models import Fare
from .base import Discovery, ProbeResult, Source, month_end, months_between, run_probe

URL = "https://flights.tunisair.com/en/prices/per-day"
_CELL = re.compile(r'data-departure="(\d{4}-\d\d-\d\d)".*?class="val_price_offre[^"]*">\s*([^<]*?)\s*</div>', re.S)
_DECIMALS = {"TND": 3}


def booking_url(origin: str, dest: str) -> str:
    return f"https://flights.tunisair.com/en/{origin}-{dest}/R"


def parse_price(text: str) -> tuple[Decimal, str] | None:
    """'211,000 TND' is 211 dinars (three decimals); '1 093,50 EUR' and '€ 93' work as well."""
    match = re.search(r"\d[\d\s .,]*", text)
    code = re.search(r"[A-Z]{3}", text)
    currency = code.group(0) if code else "EUR" if "€" in text else ""
    if not match or not currency:
        return None
    digits = re.sub(r"[\s ]", "", match.group(0)).rstrip(".,")
    head, sep, tail = digits.rpartition("," if digits.rfind(",") > digits.rfind(".") else ".")
    if not sep or (len(tail) == 3 and _DECIMALS.get(currency, 2) != 3):  # no separator, or a thousands separator
        head, tail = head + tail, ""
    whole = re.sub(r"[.,]", "", head)
    try:
        return Decimal(f"{whole}.{tail or 0}"), currency
    except InvalidOperation:
        return None


class TunisairSource(Source):
    name = "tunisair"

    def __init__(self, http: PoliteClient, breaker: CircuitBreaker, fx: Fx | None = None) -> None:
        super().__init__(http, breaker)
        self.fx = fx or Fx()

    def parse_month(self, origin: str, dest: str, payload: dict[str, Any]) -> list[Fare]:
        out = []
        for day_text, price_text in _CELL.findall(payload["view"]):
            parsed = parse_price(price_text)
            eur = self.fx.to_eur(*parsed) if parsed else None
            if parsed is None or eur is None or eur <= 0:
                continue
            out.append(
                Fare(
                    origin=origin, dest=dest, dep_date=date.fromisoformat(day_text), carrier="TU", price_eur=eur, price_orig=parsed[0],
                    currency_orig=parsed[1], bag_label=bag_label("TU"), source=self.name, slot="day", booking_url=booking_url(origin, dest),
                )
            )  # fmt: skip
        return out

    def fetch_month(self, origin: str, dest: str, month: date) -> list[Fare]:
        params = {"date": month.replace(day=1).isoformat(), "from": origin, "to": dest, "tripDuration": "0", "tripType": "O"}
        fares = self.parse_month(origin, dest, self.http.get_json(URL, params))
        return [f for f in fares if month.replace(day=1) <= f.dep_date <= month_end(month.replace(day=1))]

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        fares = [f for m in months_between(date_from, date_to) for f in self.fetch_month(origin, dest, m)]
        return [f for f in fares if date_from <= f.dep_date <= date_to]

    def discover_routes(self, origin: str) -> Discovery:
        return Discovery()  # seeded: Tunisair flies SXB, FRA and ZRH from our list

    def probe(self, today: date) -> list[ProbeResult]:
        month = (today.replace(day=1) + timedelta(days=64)).replace(day=1)

        def calendar() -> str:
            fares = self.fetch_month("TUN", "SXB", month)
            if not fares:
                raise ValueError("no priced days")
            return f"{len(fares)} days, cheapest €{min(f.price_eur for f in fares)} (from {fares[0].currency_orig})"

        return [run_probe(self, f"calendar TUN-SXB {month:%Y-%m}", calendar)]
