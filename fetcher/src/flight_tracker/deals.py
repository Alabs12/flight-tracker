"""How good is a price? Expected price ("usually"), deal %, penalties, labels. Pure functions, no I/O.

    expected = (1 - w) * prior(distance) + w * stored median        w = 0 without history, 1 with enough
    deal %   = 1 - price / expected
    score    = 1 - (price + penalties) / expected

The prior is a line over the great-circle distance, one per distance band (docs/DECISIONS.md has the
calibration). The stored median is the exact route's once 7 days of it are known, otherwise the
destination country's in the same calendar month (15 fares make it count fully). The country's is kept as a
factor: every fare is divided by the prior of its own distance first, or else Tenerife would make Barcelona
look cheap and Los Angeles New York.

Trips to Tunisia never use the prior: there "usually" is the median of the trips we stored ourselves, and without
enough of them there is no "usually" and no label.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from math import log
from statistics import median
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

if TYPE_CHECKING:
    from .trips import Trip

Label = Literal["", "deal", "mistake"]
NIGHT_END = time(5, 0)
TUNISIA = "TN"
MIN_STORED_TRIPS = 5  # a Tunisia median of fewer trips says nothing
MISTAKE_BELOW_LOWEST = 30  # Tunisia: a mistake fare is also this many % below everything stored before
MISTAKE_WEIGHT = 0.5  # "possible mistake fare" is a strong claim: at least half of "usually" must be real data


class Prior(BaseModel):
    """Euros for a return trip: per distance band a fixed base plus so many euros per km."""

    base: tuple[float, float, float] = (92.4, -128.8, 528.7)
    per_km: tuple[float, float, float] = (0.0342, 0.119, 0.0492)
    borders_km: tuple[float, float] = (2500, 6000)

    def band(self, km: float) -> int:
        return sum(km >= border for border in self.borders_km)

    def price(self, km: float) -> float:
        i = self.band(km)
        return self.base[i] + self.per_km[i] * km


class Penalties(BaseModel):
    """Euros added to the price before it is compared."""

    vacation_day: float = 10
    slow_hour: float = 8  # per hour beyond slow_factor x the best known time
    slow_factor: float = 1.6
    overnight_layover: float = 20
    self_transfer: float = 25
    night_departure: float = 15  # per direction leaving between 00:00 and 05:00


@dataclass(frozen=True)
class Sample:
    """A stored median and what it is made of."""

    median: float
    count: int


Direction = Literal["out", "back"]


@dataclass
class Stats:
    """What the database knows about usual prices. Months are calendar months: the same season of any year."""

    # Country and month: median of price / prior of that fare's distance (one-way: half the prior). count = fares
    leg_country: dict[tuple[str, int, Direction], Sample] = field(default_factory=dict)
    trip_country: dict[tuple[str, int], Sample] = field(default_factory=dict)  # return tickets
    # Exact route and month: median in euros. count = days
    leg_route: dict[tuple[str, str, int], Sample] = field(default_factory=dict)
    trip_route: dict[tuple[str, int], Sample] = field(default_factory=dict)  # (destination, month)
    # Tunisia: medians of our stored trips, in euros. count = trips
    tunisia_route: dict[tuple[str, str, int], Sample] = field(default_factory=dict)  # (origin, destination, month)
    tunisia_month: dict[int, Sample] = field(default_factory=dict)  # any airports, the month and its neighbours
    # Tunisia: lowest price stored until yesterday, per route and month
    lowest_leg: dict[tuple[str, str, int], float] = field(default_factory=dict)
    lowest_ticket: dict[tuple[str, str, int], float] = field(default_factory=dict)  # return tickets, month of departure


@dataclass(frozen=True)
class Deal:
    expected: Decimal
    pct: float  # 0.4 = 40 % below expected
    score: float  # the same after penalties
    penalty: Decimal
    label: Label
    weight: float  # share of real data in `expected`


def blend(prior: float, country: Sample | None, route: Sample | None, full_fares: int, full_days: int) -> tuple[float, float]:
    """(expected, weight of the data). The better-founded median counts; on equal footing the exact route."""
    candidates = []
    if route and route.median > 0:
        candidates.append((min(1.0, route.count / full_days), 1, route.median))
    if country and country.median > 0:
        candidates.append((min(1.0, country.count / full_fares), 0, country.median))
    if not candidates:
        return prior, 0.0
    weight, _, usual = max(candidates)
    return prior * (1 - weight) + usual * weight, weight


def _sum(a: Sample | None, b: Sample | None) -> Sample | None:
    """Out and back: as well founded as the thinner one."""
    return Sample(a.median + b.median, min(a.count, b.count)) if a and b else None


@dataclass
class Engine:
    prior: Prior
    penalties: Penalties
    stats: Stats
    countries: dict[str, str]  # airport -> country code
    distances: dict[tuple[str, str], float]
    best_minutes: dict[str, int] = field(default_factory=dict)  # destination -> shortest known way out and back
    full_fares: int = 15
    full_days: int = 7
    deal_pct: float = 40
    mistake_pct: float = 60

    def expected(self, trip: Trip) -> tuple[float, float]:
        out, back = trip.out, trip.ret
        prior = self.prior.price((self.distances.get((out.origin, out.dest), 1500) + self.distances.get((back.dest, back.origin), 1500)) / 2)
        country, month_out, month_back = self.countries.get(out.dest, ""), trip.out_date.month, trip.ret_date.month
        if trip.kind == "legs":
            s = self.stats
            there, home = s.leg_country.get((country, month_out, "out")), s.leg_country.get((self.countries.get(back.origin, ""), month_back, "back"))
            by_country = Sample(prior * (there.median + home.median) / 2, min(there.count, home.count)) if there and home else None
            by_route = _sum(s.leg_route.get((out.origin, out.dest, month_out)), s.leg_route.get((back.origin, back.dest, month_back)))
        else:
            factor = self.stats.trip_country.get((country, month_out))
            by_country = Sample(prior * factor.median, factor.count) if factor else None
            by_route = self.stats.trip_route.get((out.dest, month_out))
        value, weight = blend(prior, by_country, by_route, self.full_fares, self.full_days)
        return max(value, 1.0), weight

    def to_tunisia(self, trip: Trip) -> bool:
        return self.countries.get(trip.out.dest) == TUNISIA

    def usual_tunisia(self, trip: Trip) -> float | None:
        """Median of our stored trips: same airports and month, else all of Tunisia within a month."""
        month = trip.out_date.month
        for sample in (self.stats.tunisia_route.get((trip.out.origin, trip.out.dest, month)), self.stats.tunisia_month.get(month)):
            if sample and sample.count >= MIN_STORED_TRIPS and sample.median > 0:
                return sample.median
        return None

    def lowest_tunisia(self, trip: Trip) -> float | None:
        """What the cheapest trip on this route and month could have cost with everything stored until yesterday."""
        out, back, s = trip.out, trip.ret, self.stats
        known = [s.lowest_ticket.get((out.origin, out.dest, trip.out_date.month))]
        there = s.lowest_leg.get((out.origin, out.dest, trip.out_date.month))
        home = s.lowest_leg.get((back.origin, back.dest, trip.ret_date.month))
        known.append(there + home if there is not None and home is not None else None)
        return min((x for x in known if x is not None), default=None)

    def penalty(self, trip: Trip, penalise_vacation: bool = True) -> float:
        p = self.penalties
        total = p.vacation_day * trip.vacation.days if penalise_vacation else 0.0
        best = self.best_minutes.get(trip.out.dest)
        if best and trip.minutes is not None:
            total += p.slow_hour * max(0.0, trip.minutes - p.slow_factor * best) / 60
        if trip.overnight_layover:
            total += p.overnight_layover
        if trip.self_transfer or trip.separate_tickets:
            total += p.self_transfer
        total += p.night_departure * sum(leaves_at_night(j.first.dep_time) for j in (trip.out, trip.ret))
        return total

    def rate(self, trip: Trip, penalise_vacation: bool = True) -> Deal | None:
        """None: a Tunisia trip without enough stored trips to compare with."""
        tunisian = self.to_tunisia(trip)
        if tunisian:
            usual = self.usual_tunisia(trip)
            if usual is None:
                return None
            expected, weight = usual, 1.0
        else:
            expected, weight = self.expected(trip)
        price, penalty = float(trip.total), self.penalty(trip, penalise_vacation)
        pct = 1 - price / expected
        label = self.label(pct, weight)
        if tunisian and label == "mistake":
            lowest = self.lowest_tunisia(trip)
            if lowest is None or round(100 * (1 - price / lowest), 1) < MISTAKE_BELOW_LOWEST:
                label = "deal"
        return Deal(
            expected=Decimal(str(round(expected, 2))), pct=pct, score=1 - (price + penalty) / expected, penalty=Decimal(str(round(penalty, 2))),
            label=label, weight=weight,
        )  # fmt: skip

    def label(self, pct: float, weight: float = 1.0) -> Label:
        rounded = round(100 * pct, 1)  # 39.96 % is shown as 40 %
        if rounded >= self.mistake_pct and weight >= MISTAKE_WEIGHT:
            return "mistake"
        return "deal" if rounded >= self.deal_pct else ""


def leaves_at_night(clock: time | None) -> bool:
    return clock is not None and clock < NIGHT_END


def overnight(arrival: datetime, departure: datetime) -> bool:
    """A layover that contains the whole night from 01:00 to 05:00."""
    night = datetime.combine(arrival.date(), time(1))
    if arrival > night:
        night += timedelta(days=1)
    return departure >= night + timedelta(hours=4)


# --- calibration -------------------------------------------------------------------------------------


def fit_prior(points: Sequence[tuple[float, float]], start: Prior | None = None) -> Prior:
    """Per band the line with the smallest sum of |log(price / line)|: the typical price, whatever the outliers.
    A band with fewer than 10 points keeps its numbers."""
    start = start or Prior()
    base, per_km = list(start.base), list(start.per_km)
    for i in range(3):
        inside = [(km, p) for km, p in points if start.band(km) == i and p > 0]
        if len(inside) >= 10:
            base[i], per_km[i] = _fit_line(inside)
    return Prior(base=(base[0], base[1], base[2]), per_km=(per_km[0], per_km[1], per_km[2]), borders_km=start.borders_km)


def _fit_line(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    a, b = median(p for _, p in points), 0.0
    best = (float("inf"), a, b)
    for _ in range(200):
        values = [max(10.0, a + b * km) for km, _ in points]
        errors = [log(p / v) for (_, p), v in zip(points, values, strict=True)]
        loss = sum(abs(e) for e in errors)
        if loss < best[0]:
            best = (loss, a, b)
        # reweighted least squares on the linearised logarithm
        s = sx = sxx = sy = sxy = 0.0
        for (km, _), v, e in zip(points, values, errors, strict=True):
            w, y = 1 / (v * v * max(abs(e), 0.02)), v * (1 + e)
            s, sx, sxx, sy, sxy = s + w, sx + w * km, sxx + w * km * km, sy + w * y, sxy + w * km * y
        det = s * sxx - sx * sx
        if abs(det) < 1e-12:
            break
        b = max(0.0, (s * sxy - sx * sy) / det)  # farther is never cheaper
        a = (sy - b * sx) / s
    return round(best[1], 1), round(best[2], 4)


# --- which deals are the same thing ------------------------------------------------------------------


def overlap(a: tuple[date, date], b: tuple[date, date]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def group_similar(trips: Iterable[Trip], eur: Decimal = Decimal(10)) -> list[list[Trip]]:
    """Same destination, overlapping dates, within `eur` of the group's first trip. Keeps the order given."""
    groups: list[list[Trip]] = []
    for trip in trips:
        for group in groups:
            head = group[0]
            if (
                head.out.dest == trip.out.dest
                and overlap((head.out_date, head.ret_date), (trip.out_date, trip.ret_date))
                and abs(head.total - trip.total) <= eur
            ):
                group.append(trip)
                break
        else:
            groups.append([trip])
    return groups
