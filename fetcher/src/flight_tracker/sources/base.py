"""The one interface every source implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..http import CircuitBreaker, PoliteClient
from ..models import Fare, Route, Station


@dataclass
class ProbeResult:
    source: str
    check: str
    ok: bool
    detail: str


@dataclass
class Discovery:
    routes: list[Route] = field(default_factory=list)
    stations: list[Station] = field(default_factory=list)


class Source(ABC):
    name: str = ""

    def __init__(self, http: PoliteClient, breaker: CircuitBreaker) -> None:
        self.http = http
        self.breaker = breaker

    @property
    def requests(self) -> int:
        return self.http.requests

    @abstractmethod
    def fetch_oneway(self, origin: str, dest: str, date_from: date, date_to: date) -> list[Fare]:
        """Cheapest direct fare per operating day."""

    @abstractmethod
    def discover_routes(self, origin: str) -> Discovery:
        """Direct routes this source knows from `origin`."""

    @abstractmethod
    def probe(self, today: date) -> list[ProbeResult]:
        """Small live checks for probe.yml."""

    def close(self) -> None:
        self.http.close()


def months_between(start: date, end: date) -> list[date]:
    out, cur = [], start.replace(day=1)
    while cur <= end:
        out.append(cur)
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def month_end(first: date) -> date:
    return (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def run_probe(source: Source, check: str, fn) -> ProbeResult:
    try:
        return ProbeResult(source.name, check, True, str(fn()))
    except Exception as exc:
        return ProbeResult(source.name, check, False, f"{type(exc).__name__}: {exc}"[:220])
