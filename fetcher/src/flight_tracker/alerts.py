"""Which single deal deserves this run's Telegram message. Pure functions.

Categories, highest first (docs/DECISIONS.md 72):
1. tunisia: a trip of a Tunisia watch with fewer than 3 vacation days whose price plus the vacation days is at most
   its "Alert below" (or a possible mistake fare);
2. world:   a deal of a World watch to a place not visited yet, ranked by deal score plus the region's boost;
3. short:   a deal of an Explore watch costing less than 1 vacation day, to a place not visited yet.
Inside a category possible mistake fares come first, and a bridge over a holiday counts as better by `bridge_boost`.
A mistake fare never jumps into a higher category. Similar trips (same destination, overlapping dates, about the
same price) are one thing, and nothing is repeated until it is clearly cheaper.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from .config import AppConfig
from .deals import group_similar, overlap
from .models import AirportInfo, Watch
from .regions import boost
from .trips import Trip

if TYPE_CHECKING:
    from .db import Sent

Kind = Literal["tunisia", "world", "short"]
ORDER: tuple[Kind, ...] = ("tunisia", "world", "short")


@dataclass
class Pick:
    kind: Kind
    watch: Watch
    trip: Trip
    similar: list[Trip] = field(default_factory=list)
    effective: Decimal | None = None  # Tunisia: price with the cost of the vacation days


@dataclass(frozen=True)
class Taste:
    """What matters beyond the price: places already seen, and where they are."""

    airports: dict[str, AirportInfo] = field(default_factory=dict)
    visited: frozenset[str] = frozenset()  # metro keys (models.metro_key)

    def seen(self, iata: str) -> bool:
        a = self.airports.get(iata)
        return a is not None and a.metro in self.visited

    def country(self, iata: str) -> str:
        a = self.airports.get(iata)
        return a.country_code if a else ""


def effective_price(trip: Trip, config: AppConfig) -> Decimal:
    return trip.total + Decimal(str(config.deal_penalties.vacation_day)) * Decimal(str(trip.vacation.days))


def is_repeat(trip: Trip, sent: Iterable[Sent], config: AppConfig) -> bool:
    """Reported before, itself or a similar trip, and not clearly cheaper since."""
    for s in sent:
        if s.trip_key == trip.key:
            if trip.total > s.price - config.alert_redrop_eur:
                return True
        elif (
            s.dest == trip.out.dest
            and s.out_date is not None
            and s.ret_date is not None
            and overlap((s.out_date, s.ret_date), (trip.out_date, trip.ret_date))
            and -config.alert_redrop_eur < trip.total - s.price <= config.alert_group_eur
        ):
            return True
    return False


def worth_a_message(trip: Trip, config: AppConfig) -> bool:
    """Known flights, a label, real money saved, and still a deal after the penalties."""
    d = trip.deal
    if d is None or trip.kind == "offer" or not d.label:
        return False
    return float(d.expected - trip.total) >= config.deal_min_saving_eur and 100 * d.score >= config.deal_min_score


def is_mistake(trip: Trip, config: AppConfig) -> bool:
    return worth_a_message(trip, config) and trip.deal is not None and trip.deal.label == "mistake"


def points(trip: Trip, config: AppConfig, taste: Taste, kind: Kind) -> float:
    """Deal score in % plus the boosts; higher is better."""
    score = 100 * trip.deal.score if trip.deal else 0.0
    if trip.bridge:
        score += config.bridge_boost
    if kind == "world":
        score += boost(taste.country(trip.out.dest), config.region_boost)
    return score


Entry = tuple[tuple, Watch, Trip]


def candidates(watches: Sequence[tuple[Watch, list[Trip]]], config: AppConfig, taste: Taste) -> dict[Kind, list[Entry]]:
    """Per category, best first. The sort key starts with 0 for a possible mistake fare."""
    out: dict[Kind, list[Entry]] = {k: [] for k in ORDER}
    # Tunisia's own airports are judged only by Tunisia's own limit.
    own = {d for w, _ in watches if w.mode == "tunisia" for d in (w.dests or [])}
    for watch, trips in watches:
        for t in trips:
            mistake = is_mistake(t, config)
            if watch.mode == "tunisia":
                if t.vacation.days >= config.tunisia_vacation_below:
                    continue
                effective = effective_price(t, config)
                if not (mistake or (watch.alert_below_eur is not None and effective <= watch.alert_below_eur)):
                    continue
                rank = float(effective) - (config.bridge_boost if t.bridge else 0)
                out["tunisia"].append(((not mistake, rank, t.total, t.out_date, t.key, watch.id), watch, t))
                continue
            kind: Kind = "world" if watch.mode == "world" else "short"
            if t.out.dest in own or taste.seen(t.out.dest) or not worth_a_message(t, config):
                continue
            if kind == "short" and t.vacation.days >= config.short_vacation_below:
                continue
            out[kind].append(((not mistake, -points(t, config, taste, kind), t.total, t.out_date, t.key, watch.id), watch, t))
    for entries in out.values():
        entries.sort(key=lambda e: e[0])
    return out


def choose(watches: Sequence[tuple[Watch, list[Trip]]], sent: Sequence[Sent], config: AppConfig, taste: Taste | None = None) -> Pick | None:
    """The one message of this run, or None."""
    found = candidates(watches, config, taste or Taste())
    for kind in ORDER:
        fresh = [(w, t) for _, w, t in found[kind] if not is_repeat(t, sent, config)]
        if not fresh:
            continue
        watch = fresh[0][0]
        head, *similar = group_similar([t for w, t in fresh if w is watch], config.alert_group_eur)[0]
        return Pick(kind, watch, head, similar, effective_price(head, config) if kind == "tunisia" else None)
    return None
