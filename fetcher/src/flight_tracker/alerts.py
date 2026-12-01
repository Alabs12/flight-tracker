"""Which single deal deserves this run's Telegram message. Pure functions.

Priority: Tunisia under its own "alert below" > possible mistake fare anywhere > best World deal > best
Weekend deal. Similar trips (same destination, overlapping dates, about the same price) are one thing,
and nothing is repeated until it is clearly cheaper.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from .config import AppConfig
from .deals import group_similar, overlap
from .models import Watch
from .trips import Trip

if TYPE_CHECKING:
    from .db import Sent

Kind = Literal["tunisia", "mistake", "world", "weekend"]


@dataclass
class Pick:
    kind: Kind
    watch: Watch
    trip: Trip
    similar: list[Trip] = field(default_factory=list)
    effective: Decimal | None = None  # Tunisia: price with the cost of the vacation days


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


def candidates(watches: Sequence[tuple[Watch, list[Trip]]], config: AppConfig) -> list[tuple[Kind, Watch, list[Trip]]]:
    """In order of priority; inside each, best first."""
    out: list[tuple[Kind, Watch, list[Trip]]] = []
    for watch, trips in watches:
        if watch.mode == "tunisia" and watch.alert_below_eur is not None:
            fine = [t for t in trips if effective_price(t, config) <= watch.alert_below_eur]
            out.append(("tunisia", watch, sorted(fine, key=lambda t: (effective_price(t, config), t.total, t.out_date, t.key))))

    def best(t: Trip) -> tuple:
        return (-(t.deal.score if t.deal else 0.0), t.total, t.out_date, t.key)

    # Tunisia has its own limit: there a trip is either that cheap, or so cheap that it looks like a mistake.
    own = {d for w, _ in watches if w.mode == "tunisia" and w.alert_below_eur is not None for d in (w.dests or [])}
    good = [(w, [t for t in trips if worth_a_message(t, config)]) for w, trips in watches]
    out += [("mistake", w, sorted((t for t in trips if t.deal and t.deal.label == "mistake"), key=best)) for w, trips in good]
    kinds: list[tuple[Kind, str]] = [("world", "world"), ("weekend", "explore")]
    for kind, mode in kinds:
        out += [(kind, w, sorted((t for t in trips if t.out.dest not in own), key=best)) for w, trips in good if w.mode == mode]
    return out


ORDER: dict[Kind, int] = {"tunisia": 0, "mistake": 1, "world": 2, "weekend": 3}


def choose(watches: Sequence[tuple[Watch, list[Trip]]], sent: Sequence[Sent], config: AppConfig) -> Pick | None:
    """The one message of this run, or None."""
    picks: list[tuple[tuple, Pick]] = []
    for kind, watch, trips in candidates(watches, config):
        fresh = [t for t in trips if not is_repeat(t, sent, config)]
        if not fresh:
            continue
        head, *similar = group_similar(fresh, config.alert_group_eur)[0]
        effective = effective_price(head, config) if kind == "tunisia" else None
        rank = float(effective) if effective is not None else -(head.deal.score if head.deal else 0.0)
        picks.append(((ORDER[kind], rank, watch.id), Pick(kind, watch, head, similar, effective)))
    return min(picks, key=lambda p: p[0])[1] if picks else None
