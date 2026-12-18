"""Which single deal deserves this run's Telegram message. Pure functions.

One formula on real prices, never "usually" (docs/DECISIONS.md 87). A trip is a deal when its price is at most

    line(km) x weight x (1 - vacation_penalty_pct % x days beyond the free days)
    line(km) = cheap_base_eur + cheap_eur_per_km x km        (km: great-circle from Basel, also for Frankfurt departures)

The line goes through Ala's own examples: Jeddah 4,030 km 140 €, Istanbul 1,820 km 70 €, Europe 30 to 50 €; Tokyo for
200 € is 35 % under it, Budapest for 200 € four times over. Weights: Tunisia 1.7 (about 100 € to Enfidha), Jeddah and
Medina 1.3, everything else 1. Free vacation days: 1 per 1,000 km (at least 1; a bridge over a holiday 1 more), Tunisia
3.5, Jeddah and Medina 7. Categories, highest first: tunisia, priority (Jeddah, Medina), unusual (Asia, Africa, Latin
America, the Middle East or 2,500 km and more), europe. A possible mistake fare costs at most `mistake_factor` of the
cheapest price of every other week of that place (at least `mistake_min_dates` dates known): it passes the price line,
not the vacation days, and goes first inside its own category. Visited places count only for unusual and europe.
Similar trips (same destination, overlapping dates, about the same price) are one thing, and nothing is repeated until
it is clearly cheaper.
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


def line(km: float, config: AppConfig) -> float:
    """The price of a good deal at this distance (return, 1 adult)."""
    return config.cheap_base_eur + config.cheap_eur_per_km * km


def free_days(kind: Kind, km: float, trip: Trip, config: AppConfig) -> float:
    """Vacation days a trip of this kind and distance may take before its price must be lower."""
    if kind == "tunisia":
        return config.tunisia_free_days
    if kind == "priority":
        return config.priority_free_days
    days = max(1.0, int(2 * km / config.km_per_free_day) / 2)  # half days
    return days + (config.bridge_extra_days if trip.bridge else 0)


def limit_of(kind: Kind, watch: Watch, trip: Trip, config: AppConfig, taste: Taste) -> Decimal | None:
    """The highest price that is still a deal; None: too many vacation days for any price."""
    km = taste.km(config.home_airport, trip.out.dest) or taste.km(trip.out.origin, trip.out.dest) or 0.0
    weight = {"tunisia": config.tunisia_weight, "priority": config.priority_weight}.get(kind, 1.0)
    extra = max(0.0, trip.vacation.days - free_days(kind, km, trip, config))
    factor = 1 - config.vacation_penalty_pct / 100 * extra
    if factor <= 0:
        return None
    limit = Decimal(str(round(line(km, config) * weight * factor, 2)))
    if kind == "tunisia":
        # Frankfurt, Stuttgart, Zurich: their own lower list limit counts too, and so does an optional cap on the watch
        limit = min(limit, trip.limit, *((watch.alert_below_eur,) if watch.alert_below_eur is not None else ()))
    return limit


@dataclass(frozen=True)
class Entry:
    order: tuple
    kind: Kind
    watch: Watch
    trip: Trip
    limit: Decimal | None
    mistake: bool


def candidates(watches: Sequence[tuple[Watch, list[Trip]]], config: AppConfig, taste: Taste) -> dict[Kind, list[Entry]]:
    """Per category, best first: mistake fares, then the lowest share of its limit (vacation days are in the limit
    already), a bridge counting `bridge_boost` % less."""
    out: dict[Kind, list[Entry]] = {k: [] for k in ORDER}
    tunisian = {d for w, _ in watches if w.mode == "tunisia" for d in (w.dests or [])}
    for watch, trips in watches:
        for t in trips:
            if t.kind == "offer":  # a sweep price: the flights are not known yet
                continue
            kind = kind_of(watch, t, config, taste, tunisian)
            if kind is None:
                continue
            limit = limit_of(kind, watch, t, config, taste)
            if limit is None:
                continue
            mistake = is_mistake(t, config)
            if not mistake and t.total > limit:
                continue
            base = (t.other_low if mistake else limit) or t.total
            share = float(t.total / base) - (config.bridge_boost / 100 if t.bridge else 0)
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
