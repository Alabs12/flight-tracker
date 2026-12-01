from __future__ import annotations

import os
from datetime import UTC, datetime, time
from pathlib import Path

import pytest

from flight_tracker import db
from flight_tracker.config import AppConfig
from flight_tracker.models import AirportInfo, OriginTimes
from flight_tracker.trips import EngineContext

FIXTURES = Path(__file__).parent / "fixtures"
TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://flight:flight@localhost:5433/flight_test")
NOW = datetime(2026, 11, 30, 9, 40, tzinfo=UTC)


def airport(iata: str, lat: float, lon: float, tz: str = "Europe/Berlin", city: str = "") -> AirportInfo:
    return AirportInfo(iata=iata, city=city or iata, lat=lat, lon=lon, tz=tz)


AIRPORTS = {
    a.iata: a
    for a in (
        airport("BSL", 47.60, 7.52, "Europe/Paris", "Basel"),
        airport("SXB", 48.54, 7.63, "Europe/Paris", "Strasbourg"),
        airport("FKB", 48.78, 8.08, city="Karlsruhe"),
        airport("STR", 48.69, 9.22, city="Stuttgart"),
        airport("TUN", 36.85, 10.23, "Africa/Tunis", "Tunis"),
        airport("NBE", 36.08, 10.44, "Africa/Tunis", "Enfidha"),
        airport("STN", 51.89, 0.24, "Europe/London", "London"),
        airport("BUD", 47.44, 19.26, "Europe/Budapest", "Budapest"),
        airport("DUB", 53.42, -6.27, "Europe/Dublin", "Dublin"),
        airport("BCN", 41.30, 2.08, "Europe/Madrid", "Barcelona"),
        airport("TIA", 41.41, 19.72, "Europe/Tirane", "Tirana"),
        airport("DXB", 25.25, 55.36, "Asia/Dubai", "Dubai"),
        airport("JFK", 40.64, -73.78, "America/New_York", "New York"),
        airport("BKK", 13.69, 100.75, "Asia/Bangkok", "Bangkok"),
        airport("ZRH", 47.46, 8.55, "Europe/Zurich", "Zurich"),
    )
}
ORIGIN_TIMES = {
    "BSL": OriginTimes(after_work=time(18), half_day=time(14)),
    "SXB": OriginTimes(after_work=time(18), half_day=time(14)),
    "FKB": OriginTimes(after_work=time(18, 15), half_day=time(14, 15)),
    "STR": OriginTimes(after_work=time(19, 30), half_day=time(15, 30)),
}


@pytest.fixture
def ctx() -> EngineContext:
    return EngineContext(AppConfig(), ORIGIN_TIMES, AIRPORTS, NOW.date())


@pytest.fixture
def conn():
    """A fresh database per test. Skips locally without Postgres; CI sets REQUIRE_DB=1."""
    import psycopg

    base, name = TEST_DB.rsplit("/", 1)
    if not name.endswith("_test"):
        pytest.exit("TEST_DATABASE_URL must point to a database ending in _test: it is wiped")
    admin_db = os.environ.get("TEST_ADMIN_DB", "flight")
    try:
        with psycopg.connect(f"{base}/{admin_db}", autocommit=True, connect_timeout=3) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            admin.execute(f'CREATE DATABASE "{name}"')
    except psycopg.OperationalError as exc:
        if os.environ.get("REQUIRE_DB"):
            raise
        pytest.skip(f"no Postgres: {exc}")
    with db.connect(TEST_DB) as connection:
        db.migrate(connection)
        yield connection
