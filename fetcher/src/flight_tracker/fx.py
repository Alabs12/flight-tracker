"""EUR conversion with the free daily ECB reference rates (Wizz prices in the departure currency)."""

from __future__ import annotations

import logging
import re
from decimal import Decimal

import httpx

log = logging.getLogger(__name__)
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"

# Approximate rates for currencies the ECB does not quote (or as a cold-start fallback).
FALLBACK = {
    "CHF": "0.93", "GBP": "0.87", "HUF": "390", "PLN": "4.25", "RON": "5.09", "CZK": "24.5", "SEK": "11.0",
    "NOK": "11.7", "DKK": "7.46", "USD": "1.16", "BGN": "1.95583", "ISK": "143", "TRY": "49", "ILS": "3.8",
    "ALL": "97", "MKD": "61.6", "RSD": "117.2", "BAM": "1.95583", "GEL": "3.15", "AMD": "445", "MDL": "19.8",
    "MAD": "10.6", "TND": "3.4", "AED": "4.26", "JOD": "0.82", "EGP": "55", "UAH": "49",
}  # fmt: skip


def parse_ecb(xml: str) -> dict[str, Decimal]:
    return {c: Decimal(r) for c, r in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([\d.]+)['\"]", xml)}


def fetch_ecb(transport: httpx.BaseTransport | None = None) -> dict[str, Decimal]:
    try:
        with httpx.Client(timeout=15, transport=transport) as client:
            return parse_ecb(client.get(ECB_URL).text)
    except httpx.HTTPError as exc:
        log.warning("ECB rates unavailable: %s", exc)
        return {}


class Fx:
    def __init__(self, rates: dict[str, Decimal] | None = None) -> None:
        self.rates = {**{c: Decimal(r) for c, r in FALLBACK.items()}, **(rates or {})}

    def to_eur(self, amount: Decimal, currency: str) -> Decimal | None:
        if currency == "EUR":
            return amount.quantize(Decimal("0.01"))
        rate = self.rates.get(currency)
        return (amount / rate).quantize(Decimal("0.01")) if rate else None
