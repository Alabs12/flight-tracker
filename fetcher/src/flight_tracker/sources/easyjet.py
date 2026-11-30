"""easyJet: no usable public fare endpoint (checked 2026-11-30, see docs/sources.md).

The fare and availability endpoints answer 403 "Access Denied" (Akamai bot protection), which we do
not work around. easyJet is covered through Google Flights. The adapter stays so that the probe
notices if that ever changes.
"""

from __future__ import annotations

from datetime import date

from ..http import SourceBlocked
from ..models import Fare
from .base import Discovery, ProbeResult, Source, run_probe

FARES_URL = "https://www.easyjet.com/api/routepricing/v3/searchfares/GetLowestDailyFares"


class EasyjetSource(Source):
    name = "easyjet"

    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        raise SourceBlocked("easyJet has no public fare endpoint; covered by Google Flights")

    def discover_routes(self, origin: str) -> Discovery:
        return Discovery()

    def probe(self, today: date) -> list[ProbeResult]:
        def check() -> str:
            params = {"departureAirport": "BSL", "arrivalAirport": "NBE", "currency": "EUR"}
            response = self.http.request("GET", FARES_URL, params=params)
            return f"HTTP {response.status_code}, {len(response.content)} bytes: no longer blocked, worth a look"

        result = run_probe(self, "GetLowestDailyFares BSL-NBE", check)
        if not result.ok and "SourceBlocked" in result.detail:
            result.detail += " (expected: covered by Google Flights)"
        return [result]
