"""Which trips deserve a Telegram message, and which were already reported (PLAN §6)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from .config import AppConfig
from .models import Watch
from .trips import Journey, Trip

History = list[tuple[datetime, Decimal]]  # ascending, one entry per price change
Baselines = dict[tuple[str, str, date], tuple[Decimal, int]]


@dataclass
class Alert:
    watch: Watch
    trip: Trip
    reasons: list[str]
    previous_low: Decimal | None = None
    baseline: Decimal | None = None


def price_at(history: History, moment: datetime) -> Decimal | None:
    current = None
    for seen_at, price in history:
        if seen_at > moment:
            break
        current = price
    return current


def previous_low(legs: list[History], now: datetime, min_days: int) -> Decimal | None:
    """Lowest earlier total of the trip. None until every leg has `min_days` of history."""
    if not legs or any(not h for h in legs):
        return None
    start = max(h[0][0] for h in legs)  # the trip exists once all legs do
    if now - start < timedelta(days=min_days):
        return None
    moments = sorted({start, *(t for h in legs for t, _ in h if start <= t < now)})
    totals = []
    for moment in moments:
        prices = [price_at(h, moment) for h in legs]
        totals.append(sum((p for p in prices if p is not None), Decimal(0)))
    return min(totals) if totals else None


def baseline_total(trip: Trip, baselines: Baselines, min_days: int) -> Decimal | None:
    """Sum of the 30-day medians of both directions' route + month."""
    total = Decimal(0)
    for journey in (trip.out, trip.ret):
        part = _journey_baseline(journey, baselines, min_days)
        if part is None:
            return None
        total += part
    return total


def _journey_baseline(journey: Journey, baselines: Baselines, min_days: int) -> Decimal | None:
    total = Decimal(0)
    for leg in journey.legs:
        row = baselines.get((leg.origin, leg.dest, leg.dep_date.replace(day=1)))
        if row is None or row[1] < min_days:
            return None
        total += row[0]
    return total


def evaluate(watch: Watch, trips: list[Trip], hist: dict[int, History], baselines: Baselines, config: AppConfig, now: datetime) -> list[Alert]:
    alerts = []
    seen: set[str] = set()
    for trip in sorted(trips, key=lambda t: t.total):
        if trip.key in seen:  # same trip with another vacation cost: the cheapest one speaks
            continue
        seen.add(trip.key)
        reasons = []
        if trip.total <= trip.limit:
            reasons.append("under_max")
        low = base = None
        if trip.total <= trip.limit * Decimal(str(config.alert_price_factor)):
            legs = [hist.get(leg.id, []) for leg in (*trip.out.legs, *trip.ret.legs)]
            low = previous_low(legs, now, config.alert_atl_min_days)
            if low is not None and trip.total < low:
                reasons.append("all_time_low")
            base = baseline_total(trip, baselines, config.alert_baseline_min_days)
            if base is not None and trip.total <= base * (100 - config.alert_big_drop_pct) / 100:
                reasons.append("big_drop")
        if reasons:
            alerts.append(Alert(watch, trip, reasons, low, base))
    return alerts


def dedupe(alerts: list[Alert], lowest: dict[str, Decimal], redrop: Decimal) -> list[Alert]:
    """New trips, or trips at least `redrop` below the lowest price already reported."""
    return [a for a in alerts if a.trip.key not in lowest or a.trip.total <= lowest[a.trip.key] - redrop]


def split_top(alerts: list[Alert], top_n: int) -> tuple[list[Alert], list[Alert]]:
    ordered = sorted(alerts, key=lambda a: (a.trip.total, a.trip.out_date, a.trip.key))
    return ordered[:top_n], ordered[top_n:]
