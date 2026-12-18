"""Which single deal deserves this run's Telegram message. Pure functions.

Fixed price limits on real prices, no "usually" (docs/DECISIONS.md 82). Categories, highest first:
1. tunisia:  a trip of a Tunisia watch under its "Alert below" (and its airports' own limit) with fewer than
             `tunisia_vacation_below` vacation days;
2. priority: Jeddah, Medina (`priority_dests`) under `priority_alert_eur` with at most `priority_vacation_max` days;
3. unusual:  Asia, Africa, Latin America, the Middle East or anything from `unusual_min_km` away, under
             `unusual_eur_per_100km` per 100 km of distance (Istanbul 70 €, Jeddah 140 €: 3.9 and 3.5 €);
4. europe:   everything else under `europe_alert_eur` with at most `europe_vacation_max` vacation days, or
             `bridge_max_days` when the trip bridges a Baden-Württemberg holiday.
A possible mistake fare costs at most `mistake_factor` of the cheapest price of every other date of that place
(at least `mistake_min_dates` of them known): it passes any price limit, never the vacation limits, and goes first
inside its own category. Visited places count only for categories 3 and 4. Similar trips (same destination,
overlapping dates, about the same price) are one thing, and nothing is repeated until it is clearly cheaper.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from .config import AppConfig
from .deals import group_similar, overlap
from .geo import distance_km
from .models import AirportInfo, Watch
from .regions import region
from .trips import Trip

if TYPE_CHECKING:
    from .db import Sent

Kind = Literal["tunisia", "priority", "unusual", "europe"]
ORDER: tuple[Kind, ...] = ("tunisia", "priority", "unusual", "europe")


@dataclass
class Pick:
    kind: Kind
    watch: Watch
    trip: Trip
    similar: list[Trip] = field(default_factory=list)
    limit: Decimal | None = None  # the price limit it is under
    mistake: bool = False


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

    def km(self, origin: str, dest: str) -> float | None:
        a, b = self.airports.get(origin), self.airports.get(dest)
        return distance_km(a, b) if a and b else None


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


def is_mistake(trip: Trip, config: AppConfig) -> bool:
    """At most half (mistake_factor) of the cheapest price of every other date of that place, enough dates known."""
    low = trip.other_low
    return low is not None and trip.other_dates >= config.mistake_min_dates and trip.total <= Decimal(str(config.mistake_factor)) * low


def kind_of(watch: Watch, trip: Trip, config: AppConfig, taste: Taste, tunisian: set[str]) -> Kind | None:
    """The category, or None: a Tunisian airport outside the Tunisia watch, or a place already seen."""
    if watch.mode == "tunisia":
        return "tunisia"
    dest = trip.out.dest
    if dest in tunisian:
        return None
    if dest in config.priority_dests:
        return "priority"  # like Tunisia: a place to go back to, visited or not
    if taste.seen(dest):
        return None
    km = taste.km(trip.out.origin, dest)
    if region(taste.country(dest)) in config.unusual_regions or (km is not None and km >= config.unusual_min_km):
        return "unusual"
    return "europe"


def limit_of(kind: Kind, watch: Watch, trip: Trip, config: AppConfig, taste: Taste) -> tuple[Decimal | None, float | None]:
    """(price limit, vacation days limit). A price limit of None: only a mistake fare can make a message."""
    if kind == "tunisia":
        # Frankfurt, Stuttgart, Zurich: their own lower list limit counts too (the way there costs)
        return (min(watch.alert_below_eur, trip.limit) if watch.alert_below_eur is not None else None), None
    if kind == "priority":
        return Decimal(str(config.priority_alert_eur)), config.priority_vacation_max
    if kind == "unusual":
        km = taste.km(trip.out.origin, trip.out.dest) or 0.0
        per_km = Decimal(str(round(config.unusual_eur_per_100km * km / 100, 2)))
        return max(Decimal(str(config.europe_alert_eur)), per_km), None
    allowed = max(config.europe_vacation_max, config.bridge_max_days) if trip.bridge else config.europe_vacation_max
    return Decimal(str(config.europe_alert_eur)), allowed


@dataclass(frozen=True)
class Entry:
    order: tuple
    kind: Kind
    watch: Watch
    trip: Trip
    limit: Decimal | None
    mistake: bool


def candidates(watches: Sequence[tuple[Watch, list[Trip]]], config: AppConfig, taste: Taste) -> dict[Kind, list[Entry]]:
    """Per category, best first: mistake fares, then the lowest share of the limit (a vacation day counts
    `deal_penalties.vacation_day` euros, a bridge `bridge_boost` % less)."""
    out: dict[Kind, list[Entry]] = {k: [] for k in ORDER}
    tunisian = {d for w, _ in watches if w.mode == "tunisia" for d in (w.dests or [])}
    day_cost = Decimal(str(config.deal_penalties.vacation_day))
    for watch, trips in watches:
        for t in trips:
            if t.kind == "offer":  # a sweep price: the flights are not known yet
                continue
            kind = kind_of(watch, t, config, taste, tunisian)
            if kind is None:
                continue
            limit, max_days = limit_of(kind, watch, t, config, taste)
            if (max_days is not None and t.vacation.days > max_days) or (kind == "tunisia" and t.vacation.days >= config.tunisia_vacation_below):
                continue
            mistake = is_mistake(t, config)
            if not mistake and (limit is None or t.total > limit):
                continue
            base = (t.other_low if mistake else limit) or t.total
            share = float((t.total + day_cost * Decimal(str(t.vacation.days))) / base) - (config.bridge_boost / 100 if t.bridge else 0)
            out[kind].append(Entry((not mistake, share, t.total, t.out_date, t.key, watch.id), kind, watch, t, limit, mistake))
    for entries in out.values():
        entries.sort(key=lambda e: e.order)
    return out


def choose(watches: Sequence[tuple[Watch, list[Trip]]], sent: Sequence[Sent], config: AppConfig, taste: Taste | None = None) -> Pick | None:
    """The one message of this run, or None."""
    found = candidates(watches, config, taste or Taste())
    for kind in ORDER:
        fresh = [e for e in found[kind] if not is_repeat(e.trip, sent, config)]
        if not fresh:
            continue
        first = fresh[0]
        head, *similar = group_similar([e.trip for e in fresh if e.watch is first.watch], config.alert_group_eur)[0]
        return Pick(kind, first.watch, head, similar, first.limit, first.mistake)
    return None
