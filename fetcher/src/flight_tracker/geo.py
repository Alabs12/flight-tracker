"""Distance and flight-time estimates (used only where a source omits the arrival time)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from math import asin, cos, radians, sin, sqrt
from zoneinfo import ZoneInfo

from .models import AirportInfo


def distance_km(a: AirportInfo, b: AirportInfo) -> float:
    dlat, dlon = radians(b.lat - a.lat), radians(b.lon - a.lon)
    h = sin(dlat / 2) ** 2 + cos(radians(a.lat)) * cos(radians(b.lat)) * sin(dlon / 2) ** 2
    return 12742 * asin(sqrt(h))


def block_minutes(a: AirportInfo, b: AirportInfo) -> int:
    return round(45 + distance_km(a, b) / 12)  # about 720 km/h plus taxi, climb and approach


def local_to_utc(day: date, clock: time, airport: AirportInfo) -> datetime:
    return datetime.combine(day, clock, tzinfo=ZoneInfo(airport.tz)).astimezone(ZoneInfo("UTC"))


def estimate_arrival(day: date, clock: time, a: AirportInfo, b: AirportInfo) -> tuple[date, time]:
    arrival = local_to_utc(day, clock, a) + timedelta(minutes=block_minutes(a, b))
    local = arrival.astimezone(ZoneInfo(b.tz))
    return local.date(), local.time().replace(second=0, microsecond=0)
