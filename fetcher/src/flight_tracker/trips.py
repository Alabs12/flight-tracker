"""Trip engine: builds round trips from stored one-way legs. Pure functions, no I/O."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from .config import AppConfig
from .deals import Deal, Engine, overnight
from .geo import block_minutes, estimate_arrival, local_to_utc
from .models import AirportInfo, OriginTimes, Pattern, Watch
from .vacation import VacationCost, VacationRules, bridge, is_working_day, vacation_cost, weekday_holidays

SELF_TRANSFER_WARNING = (
    "Self-transfer: separate tickets, no protection if a flight is delayed or cancelled. Bags must be collected and checked in again."
)
KIWI_WARNING = (
    "Combination by Kiwi.com of airlines that do not cooperate. Booked at Kiwi, its own guarantee applies if you miss a connection; "
    "bags may have to be checked in again."
)
DEFAULT_TIMES = OriginTimes(after_work=time(19, 30), half_day=time(15, 30))


@dataclass(frozen=True)
class Leg:
    id: int
    origin: str
    dest: str
    dep_date: date
    price: Decimal
    dep_time: time | None = None
    dep_not_before: time | None = None
    arr_date: date | None = None
    arr_time: time | None = None
    carrier: str = ""
    stops: int = 0
    source: str = ""
    separate_tickets: bool = False  # one booking, but airlines that do not cooperate (Kiwi)
    duration_min: int | None = None
    overnight_layover: bool = False

    @property
    def earliest_dep(self) -> time | None:
        return self.dep_time if self.dep_time is not None else self.dep_not_before

    @property
    def key(self) -> str:
        return f"{self.origin}-{self.dest}:{self.dep_date}"


@dataclass(frozen=True)
class Journey:
    """One direction: a single fare, or several separate tickets via a hub."""

    legs: tuple[Leg, ...]

    @property
    def origin(self) -> str:
        return self.legs[0].origin

    @property
    def dest(self) -> str:
        return self.legs[-1].dest

    @property
    def price(self) -> Decimal:
        return sum((leg.price for leg in self.legs), Decimal(0))

    @property
    def first(self) -> Leg:
        return self.legs[0]

    @property
    def last(self) -> Leg:
        return self.legs[-1]

    @property
    def self_transfer(self) -> bool:
        return len(self.legs) > 1

    @property
    def stops(self) -> int:
        return len(self.legs) - 1 + sum(leg.stops for leg in self.legs)

    @property
    def key(self) -> str:
        return ",".join(leg.key for leg in self.legs)


@dataclass(frozen=True)
class Trip:
    out: Journey
    ret: Journey
    vacation: VacationCost
    nights: int
    pattern: str
    limit: Decimal  # max price that applies to the airports involved
    warnings: tuple[str, ...] = field(default=())
    kind: Literal["legs", "bundle", "offer"] = "legs"
    band: str = ""
    minutes: int | None = None  # on the way, both directions
    overnight_layover: bool = False
    deal: Deal | None = None
    bridge: str = ""  # holiday name(s) when the trip bridges a weekday holiday (vacation.bridge)
    # Alerts only (db.alert_trips): the cheapest stored price of the same place more than a week away, and on how many dates
    other_low: Decimal | None = None
    other_dates: int = 0

    @property
    def total(self) -> Decimal:
        return self.out.price + self.ret.price

    @property
    def key(self) -> str:
        """Stable across price changes and across flight details becoming known."""
        return f"{self.out.key}|{self.ret.key}"

    @property
    def trip_minutes(self) -> int:
        return self.minutes if self.minutes is not None else 10**6

    @property
    def out_date(self) -> date:
        return self.out.first.dep_date

    @property
    def ret_date(self) -> date:
        return self.ret.last.dep_date

    @property
    def open_jaw(self) -> bool:
        return self.out.origin != self.ret.dest or self.out.dest != self.ret.origin

    @property
    def self_transfer(self) -> bool:
        return self.out.self_transfer or self.ret.self_transfer

    @property
    def separate_tickets(self) -> bool:
        return any(leg.separate_tickets for leg in (*self.out.legs, *self.ret.legs))

    @property
    def stops(self) -> int:
        return max(self.out.stops, self.ret.stops)


@dataclass
class EngineContext:
    config: AppConfig
    origin_times: dict[str, OriginTimes]
    airports: dict[str, AirportInfo] = field(default_factory=dict)
    today: date = field(default_factory=date.today)

    @property
    def rules(self) -> VacationRules:
        return VacationRules(self.config.half_day_return_arrival, self.config.night_arrival_cutoff)

    def times(self, iata: str) -> OriginTimes:
        return self.origin_times.get(iata, DEFAULT_TIMES)

    def arrival_bound(self, leg: Leg) -> datetime | None:
        """Local arrival, or a safe upper bound when the source did not tell."""
        if leg.arr_date and leg.arr_time is not None:
            return datetime.combine(leg.arr_date, leg.arr_time)
        a, b = self.airports.get(leg.origin), self.airports.get(leg.dest)
        if leg.dep_time is not None and a and b:
            return datetime.combine(*estimate_arrival(leg.dep_date, leg.dep_time, a, b)) + timedelta(minutes=20)
        if a and b:  # unknown departure: assume the last minute of the day
            return datetime.combine(leg.dep_date, time(23, 59)) + timedelta(minutes=block_minutes(a, b) + 120)
        return None

    def leg_minutes(self, leg: Leg) -> int | None:
        if leg.duration_min is not None:
            return leg.duration_min
        a, b = self.airports.get(leg.origin), self.airports.get(leg.dest)
        if not (a and b and leg.dep_time is not None and leg.arr_date and leg.arr_time is not None):
            return None
        length = local_to_utc(leg.arr_date, leg.arr_time, b) - local_to_utc(leg.dep_date, leg.dep_time, a)
        return round(length.total_seconds() / 60) if length > timedelta(0) else None

    def journey_minutes(self, journey: Journey) -> int | None:
        total = 0
        for i, leg in enumerate(journey.legs):
            minutes = self.leg_minutes(leg)
            if minutes is None:
                return None
            total += minutes
            if i:
                before = journey.legs[i - 1]
                if before.arr_date is None or before.arr_time is None or leg.dep_time is None:
                    return None
                total += round(
                    (datetime.combine(leg.dep_date, leg.dep_time) - datetime.combine(before.arr_date, before.arr_time)).total_seconds() / 60
                )
        return total

    def waits_overnight(self, journey: Journey) -> bool:
        if any(leg.overnight_layover for leg in journey.legs):
            return True
        return any(
            before.arr_date is not None and before.arr_time is not None and after.dep_time is not None
            and overnight(datetime.combine(before.arr_date, before.arr_time), datetime.combine(after.dep_date, after.dep_time))
            for before, after in pairwise(journey.legs)
        )  # fmt: skip

    def with_travel(self, trip: Trip) -> Trip:
        """Adds the time on the way and whether a night is spent waiting."""
        out, back = self.journey_minutes(trip.out), self.journey_minutes(trip.ret)
        return replace(
            trip, minutes=out + back if out is not None and back is not None and trip.kind != "offer" else None,
            overnight_layover=self.waits_overnight(trip.out) or self.waits_overnight(trip.ret),
        )  # fmt: skip

    def with_bridge(self, trip: Trip) -> Trip:
        return replace(trip, bridge=bridge(trip.out_date, trip.ret_date, trip.vacation.days, self.config.bridge_max_days))

    def best_minutes(self, legs: Iterable[Leg], homes: set[str]) -> dict[str, int]:
        """Shortest known way to each destination and back."""
        ways: dict[tuple[str, bool], int] = {}
        for leg in legs:
            out = leg.origin in homes
            if not out and leg.dest not in homes:
                continue
            minutes = self.leg_minutes(leg)
            if minutes is not None:
                key = (leg.dest if out else leg.origin, out)
                ways[key] = min(minutes, ways.get(key, minutes))
        return {d: m + ways[d, False] for (d, out), m in ways.items() if out and (d, False) in ways}

    def cost(self, out: Journey, ret: Journey) -> VacationCost:
        return vacation_cost(
            out_date=out.first.dep_date,
            out_time=out.first.dep_time,
            out_not_before=out.first.dep_not_before,
            ret_date=ret.last.dep_date,
            ret_arr_date=ret.last.arr_date,
            ret_arr_time=ret.last.arr_time,
            times=self.times(out.origin),
            rules=self.rules,
        )


def in_watch_window(watch: Watch, out_date: date, today: date) -> bool:
    if out_date < today:
        return False
    return not ((watch.date_from and out_date < watch.date_from) or (watch.date_to and out_date > watch.date_to))


def build_trips(watch: Watch, legs: Iterable[Leg], ctx: EngineContext, *, cap: bool = True) -> list[Trip]:
    """All trips worth keeping for this watch, cheapest first."""
    trips = _tunisia(watch, list(legs), ctx) if watch.mode == "tunisia" else _explore(watch, list(legs), ctx)
    return _prune(watch, trips, ctx, cap)


def rate_trips(trips: list[Trip], ctx: EngineContext, engine: Engine) -> list[Trip]:
    full = [ctx.with_bridge(ctx.with_travel(t)) for t in trips]
    return [replace(t, deal=engine.rate(t)) for t in full]


def browse_ceiling(watch: Watch, config: AppConfig) -> Decimal:
    return max(watch.max_price_eur * Decimal(str(config.browse_factor)), watch.max_price_eur + 60)


# --- Tunisia -----------------------------------------------------------------------------------------


def _tunisia(watch: Watch, legs: list[Leg], ctx: EngineContext) -> list[Trip]:
    origins, dests = set(watch.origins), set(watch.dests or [])
    outs = [x for x in legs if x.stops == 0 and x.origin in origins and x.dest in dests and in_watch_window(watch, x.dep_date, ctx.today)]
    returns: dict[date, list[Leg]] = defaultdict(list)
    for leg in legs:
        if leg.stops == 0 and leg.origin in dests and leg.dest in origins:
            returns[leg.dep_date].append(leg)

    trips = []
    for out in outs:
        for nights in range(watch.nights_min, watch.nights_max + 1):
            for back in returns.get(out.dep_date + timedelta(days=nights), ()):
                o, r = Journey((out,)), Journey((back,))
                if nights == 0 and not _stay_ok(o, r, ctx):
                    continue
                cost = ctx.cost(o, r)
                if watch.max_vacation_days is not None and cost.days > watch.max_vacation_days:
                    continue
                trips.append(Trip(o, r, cost, nights, "", watch.limit_for(o.origin, r.dest)))
    return trips


# --- Explore -----------------------------------------------------------------------------------------


def bridge_pattern(config: AppConfig) -> Pattern:
    """Explore also looks for trips around weekday holidays that its day patterns would miss (Wednesday to Sunday
    around Ascension Day). Only from the prices that are fetched anyway: it adds no requests."""
    low, high = config.bridge_nights
    return Pattern(name="Bridge", depart="any", nights_min=low, nights_max=high, max_vacation_days=config.bridge_max_days, bridge=True)


def _explore(watch: Watch, legs: list[Leg], ctx: EngineContext) -> list[Trip]:
    origins = set(watch.origins)
    patterns = watch.enabled_patterns()
    if ctx.config.bridge_search:
        patterns = [*patterns, bridge_pattern(ctx.config)]
    allowed = set(watch.dests) if watch.dests else None
    connecting_ok = watch.max_stops > 0

    by_origin: dict[str, list[Leg]] = defaultdict(list)
    by_dest: dict[str, list[Leg]] = defaultdict(list)
    for leg in legs:
        if leg.stops and not connecting_ok:
            continue
        by_origin[leg.origin].append(leg)
        by_dest[leg.dest].append(leg)

    def dest_ok(iata: str) -> bool:
        return iata not in origins and (allowed is None or iata in allowed)

    outs = [Journey((x,)) for o in origins for x in by_origin[o] if in_watch_window(watch, x.dep_date, ctx.today)]
    rets = [Journey((x,)) for o in origins for x in by_dest[o]]
    direct = _pair(watch, patterns, [j for j in outs if dest_ok(j.dest)], [j for j in rets if dest_ok(j.origin)], ctx)
    direct = _only_useful_stops(direct)
    if not connecting_ok or not ctx.config.hubs:
        return direct

    combos_out = _via_hub_out(watch, patterns, outs, by_origin, ctx, dest_ok)
    combos_ret = _via_hub_ret(watch, rets, by_dest, ctx, dest_ok)
    if not combos_out and not combos_ret:
        return direct

    # A self-transfer has to fit the budget and beat the cheapest protected trip for the same dates.
    best_direct: dict[tuple[str, date, date], Decimal] = {}
    for trip in direct:
        k = (trip.out.dest, trip.out_date, trip.ret_date)
        best_direct[k] = min(trip.total, best_direct.get(k, trip.total))

    cheap_out = [j for j in outs if dest_ok(j.dest)]
    cheap_ret = [j for j in rets if dest_ok(j.origin)]
    mixed = (
        _pair(watch, patterns, combos_out, combos_ret, ctx)
        + _pair(watch, patterns, combos_out, cheap_ret, ctx)
        + _pair(watch, patterns, cheap_out, combos_ret, ctx)
    )
    kept = []
    for trip in mixed:
        known = best_direct.get((trip.out.dest, trip.out_date, trip.ret_date))
        if trip.total <= trip.limit and (known is None or trip.total < known):
            kept.append(trip)
    return direct + kept


def _only_useful_stops(trips: list[Trip]) -> list[Trip]:
    """A connecting trip has to beat the cheapest nonstop one for the same destination and dates."""
    best: dict[tuple[str, date, date], Decimal] = {}
    for trip in trips:
        if trip.stops == 0:
            k = (trip.out.dest, trip.out_date, trip.ret_date)
            best[k] = min(trip.total, best.get(k, trip.total))
    return [
        t for t in trips if t.stops == 0 or (t.out.dest, t.out_date, t.ret_date) not in best or t.total < best[t.out.dest, t.out_date, t.ret_date]
    ]


def matches_pattern(pattern: Pattern, watch: Watch, out_date: date, ret_date: date) -> bool:
    nights = (ret_date - out_date).days
    if pattern.out_dow and out_date.isoweekday() not in pattern.out_dow:
        return False
    if pattern.ret_dow and ret_date.isoweekday() not in pattern.ret_dow:
        return False
    if pattern.out_dow and pattern.ret_dow and pattern.nights_min is None and pattern.nights_max is None:
        return 1 <= nights <= 6  # e.g. Fri→Sun means the same weekend
    low = pattern.nights_min if pattern.nights_min is not None else watch.nights_min
    high = pattern.nights_max if pattern.nights_max is not None else watch.nights_max
    return low <= nights <= high and (not pattern.bridge or bool(weekday_holidays(out_date, ret_date)))


def vacation_ok(pattern: Pattern, watch: Watch, days: float) -> bool:
    if pattern.bridge:
        return 0 < days <= (pattern.max_vacation_days or 0)
    if watch.max_vacation_days is not None and days > watch.max_vacation_days:
        return False
    return pattern.max_vacation_days is None or days <= pattern.max_vacation_days


def departure_ok(pattern: Pattern, leg: Leg, ctx: EngineContext) -> bool:
    """The threshold only matters on working days: on a holiday Ala can leave any time."""
    if pattern.depart == "any" or not is_working_day(leg.dep_date):
        return True
    clock = leg.earliest_dep
    times = ctx.times(leg.origin)
    return clock is not None and clock >= (times.after_work if pattern.depart == "after_work" else times.half_day)


def _stay_ok(out: Journey, ret: Journey, ctx: EngineContext) -> bool:
    arrival = ctx.arrival_bound(out.last)
    if arrival is None or ret.first.earliest_dep is None:
        return ret.first.dep_date > out.last.dep_date
    return datetime.combine(ret.first.dep_date, ret.first.earliest_dep) - arrival >= timedelta(hours=ctx.config.min_dest_hours)


def _pair(watch: Watch, patterns: list[Pattern], outs: list[Journey], rets: list[Journey], ctx: EngineContext) -> list[Trip]:
    ceiling = browse_ceiling(watch, ctx.config)
    by_dest: dict[str, list[Journey]] = defaultdict(list)
    for ret in rets:
        by_dest[ret.origin].append(ret)
    for group in by_dest.values():
        group.sort(key=lambda j: j.price)

    trips = []
    for out in outs:
        usable = [p for p in patterns if departure_ok(p, out.first, ctx)]
        if not usable:
            continue
        out_price, out_date = out.price, out.first.dep_date
        for ret in by_dest.get(out.dest, ()):
            if out_price + ret.price > ceiling:
                break
            ret_date = ret.last.dep_date
            if ret_date < out_date:
                continue
            fitting = [p for p in usable if matches_pattern(p, watch, out_date, ret_date)]
            if not fitting:
                continue
            if (out.self_transfer or ret.self_transfer or ret_date == out_date) and not _stay_ok(out, ret, ctx):
                continue
            cost = ctx.cost(out, ret)
            pattern = next((p for p in fitting if vacation_ok(p, watch, cost.days)), None)
            if pattern is None:
                continue
            warnings: tuple[str, ...] = (SELF_TRANSFER_WARNING,) if out.self_transfer or ret.self_transfer else ()
            if any(leg.separate_tickets for leg in (*out.legs, *ret.legs)):
                warnings += (KIWI_WARNING,)
            nights = (ret_date - out_date).days
            trips.append(Trip(out, ret, cost, nights, pattern.name, watch.limit_for(out.origin, ret.dest), warnings))
    return trips


def connection_ok(arrival: datetime, departs: Leg, ctx: EngineContext, max_hours: int) -> bool:
    """Both times are local to the hub. An unknown departure counts as the start of its day."""
    clock = departs.earliest_dep or time(0, 0)
    gap = datetime.combine(departs.dep_date, clock) - arrival
    return timedelta(minutes=ctx.config.min_connection_minutes) <= gap <= timedelta(hours=max_hours)


def _cheapest(journeys: Iterable[Journey], group, keep: int) -> list[Journey]:
    buckets: dict[object, list[Journey]] = defaultdict(list)
    for j in journeys:
        buckets[group(j)].append(j)
    return [j for b in buckets.values() for j in sorted(b, key=lambda x: x.price)[:keep]]


def _via_hub_out(watch, patterns, outs, by_origin, ctx, dest_ok) -> list[Journey]:
    hubs = set(ctx.config.hubs) - set(watch.origins)
    first = [j for j in outs if j.dest in hubs and j.stops == 0 and any(departure_ok(p, j.first, ctx) for p in patterns)]
    first = _cheapest(first, lambda j: (j.origin, j.dest, j.first.dep_date), 3)
    combos = []
    for j in first:
        arrival = ctx.arrival_bound(j.last)
        if arrival is None:
            continue
        for leg in by_origin[j.dest]:
            if leg.stops or leg.dest in watch.origins or not dest_ok(leg.dest) or leg.dest == j.origin:
                continue
            if j.price + leg.price < watch.max_price_eur and connection_ok(arrival, leg, ctx, watch.max_stopover_hours):
                combos.append(Journey((j.first, leg)))
    return _cheapest(combos, lambda j: (j.origin, j.dest, j.first.dep_date, j.last.dep_date), 2)


def _via_hub_ret(watch, rets, by_dest, ctx, dest_ok) -> list[Journey]:
    hubs = set(ctx.config.hubs) - set(watch.origins)
    final = [j for j in rets if j.origin in hubs and j.stops == 0]
    final = _cheapest(final, lambda j: (j.origin, j.dest, j.first.dep_date), 3)
    combos = []
    for j in final:
        for leg in by_dest[j.origin]:
            if leg.stops or not dest_ok(leg.origin) or leg.price + j.price >= watch.max_price_eur:
                continue
            arrival = ctx.arrival_bound(leg)
            if arrival is not None and connection_ok(arrival, j.first, ctx, watch.max_stopover_hours):
                combos.append(Journey((leg, j.first)))
    return _cheapest(combos, lambda j: (j.origin, j.dest, j.first.dep_date, j.last.dep_date), 2)


# --- pruning -----------------------------------------------------------------------------------------


def _prune(watch: Watch, trips: list[Trip], ctx: EngineContext, cap: bool = True) -> list[Trip]:
    """One trip per (dates + airports, vacation cost); then everything affordable, plus the cheapest
    few per departure date so that the calendar heatmap has no holes."""
    best: dict[tuple[str, float], Trip] = {}
    for trip in trips:
        k = (trip.key, trip.vacation.days)
        known = best.get(k)
        # On equal price prefer the one with known flight times.
        if known is None or (trip.total, trip.out.first.dep_time is None) < (known.total, known.out.first.dep_time is None):
            best[k] = trip
    # Drop variants that cost more money AND at least as much vacation.
    by_key: dict[str, list[Trip]] = defaultdict(list)
    for trip in best.values():
        by_key[trip.key].append(trip)
    kept: list[Trip] = []
    for variants in by_key.values():
        variants.sort(key=lambda t: (t.vacation.days, t.total))
        cheapest: Decimal | None = None
        for trip in variants:
            if cheapest is None or trip.total < cheapest:
                kept.append(trip)
                cheapest = trip.total
    kept.sort(key=lambda t: (t.total, t.out_date))

    ceiling = browse_ceiling(watch, ctx.config)
    per_date: dict[date, int] = defaultdict(int)
    result = []
    for trip in kept:
        per_date[trip.out_date] += 1
        if trip.total <= ceiling or per_date[trip.out_date] <= ctx.config.trips_per_out_date:
            result.append(trip)
    return result[: ctx.config.max_cached_trips] if cap else result  # without: db.save_trips applies it
