"""Builds the adapters. `transport` is only set by tests and the fixture mode."""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

from ..config import AppConfig
from ..fx import Fx
from ..http import BROWSER_AGENT, USER_AGENT, CircuitBreaker, PoliteClient
from ..models import AirportInfo
from .base import Source
from .easyjet import EasyjetSource
from .google_flights import GoogleFlightsSource
from .kiwi import KiwiSource
from .ryanair import RyanairSource
from .tunisair import TunisairSource
from .volotea import VoloteaSource
from .wizz import WizzSource

# Order of a run: the sources with Tunisia routes first (Kiwi covers all of them in few requests).
FETCH_ORDER = ("kiwi", "google", "tunisair", "volotea", "ryanair", "wizz")
BROWSER_AGENT_SOURCES = ("google", "wizz")


def build_sources(
    config: AppConfig,
    airports: dict[str, AirportInfo],
    fx: Fx,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Source]:
    def client(name: str) -> PoliteClient:
        return PoliteClient(
            pacing=config.pacing_seconds.get(name, (1.0, 3.0)),
            max_requests=config.max_requests.get(name, 100),
            user_agent=BROWSER_AGENT if name in BROWSER_AGENT_SOURCES else USER_AGENT,
            transport=transport,
            sleep=sleep,
        )

    def breaker() -> CircuitBreaker:
        return CircuitBreaker(config.breaker_threshold)

    return {
        "kiwi": KiwiSource(client("kiwi"), breaker()),
        "tunisair": TunisairSource(client("tunisair"), breaker(), fx),
        "volotea": VoloteaSource(client("volotea"), breaker(), fx),
        "google": GoogleFlightsSource(client("google"), breaker(), breaker()),
        "ryanair": RyanairSource(client("ryanair"), breaker(), fx),
        "wizz": WizzSource(client("wizz"), breaker(), fx, airports),
        "easyjet": EasyjetSource(client("easyjet"), breaker()),
    }
