"""World watches: trips anywhere, judged by distance band and deal score. Pure functions, no I/O.

Three kinds of trips:
- legs:   two separately priced flights we store anyway (as in Explore);
- bundle: a return ticket with all its flights (Kiwi detail search);
- offer:  the cheapest return price of a city and week from a sweep, flights not known yet.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from .deals import Engine
from .geo import distance_km, estimate_arrival
from .models import Band, Offer, Watch
from .trips import KIWI_WARNING, SELF_TRANSFER_WARNING, EngineContext, Journey, Leg, Trip

NO_LIMIT = Decimal(10000)  # max price of a World watch without one
PER_MONTH = 3  # trips kept per destination, band and departure month
MAX_TRIPS = 4000
BUNDLE_SLACK = Decimal("1.05")  # a known ticket beats a sweep price up to 5 % lower
CONNECTION_MINUTES = 150  # assumed for far offers, whose flights are not known


@dataclass(frozen=True)
class Place:
    band: Band
    km: float


class Geography:
    """Distance and band per pair, remembered."""

    def __init__(self, watch: Watch, ctx: EngineContext) -> None:
        self.watch, self.ctx = watch, ctx
        self._seen: dict[tuple[str, str], Place | None] = {}

    def place(self, origin: str, dest: str) -> Place | None:
        key = (origin, dest)
        if key not in self._seen:
            a, b = self.ctx.airports.get(origin), self.ctx.airports.get(dest)
            km = distance_km(a, b) if a and b else None
            band = self.watch.band_for(km) if km is not None else None
            fits = km is not None and band is not None and origin in self.watch.origins_for(band)
            self._seen[key] = Place(band, km) if fits and band and km is not None else None
        return self._seen[key]


def contains_saturday(out: date, back: date) -> bool:
    return any((out + timedelta(days=i)).isoweekday() == 6 for i in range((back - out).days + 1))


def offer_legs(offer: Offer, ctx: EngineContext) -> tuple[Leg, Leg]:
    """Half of the price each; arrivals are estimates."""
    half = (offer.price_eur / 2).quantize(Decimal("0.01"))

    def leg(a: str, b: str, day: date, clock, price: Decimal) -> Leg:
        x, y = ctx.airports.get(a), ctx.airports.get(b)
        arr: tuple = (None, None)
        if x and y and clock is not None:
            arr = estimate_arrival(day, clock, x, y)
            if distance_km(x, y) > 2500:
                late = datetime.combine(*arr) + timedelta(minutes=CONNECTION_MINUTES)
                arr = (late.date(), late.time())
        return Leg(
            id=0, origin=a, dest=b, dep_date=day, price=price, dep_time=clock, arr_date=arr[0], arr_time=arr[1], stops=0, source="kiwi",
        )  # fmt: skip

    return (
        leg(offer.origin, offer.dest, offer.dep_date, offer.dep_time, half),
        leg(offer.dest, offer.origin, offer.ret_date, offer.ret_time, offer.price_eur - half),
    )


def build_world(
    watch: Watch,
    legs: Sequence[Leg],
    bundles: Iterable[tuple[Leg, Leg]],
    offers: Iterable[Offer],
    ctx: EngineContext,
    engine: Engine,
    *,
    cap: bool = True,
) -> list[Trip]:
    """Rated trips of a World watch, best deal first. Without `cap` the limit of MAX_TRIPS is left to the database (db.save_trips)."""
    geo = Geography(watch, ctx)
    trips = [
        *_from_pairs(watch, ((a, b, "bundle") for a, b in bundles), geo, ctx),
        *_from_pairs(watch, ((*offer_legs(o, ctx), "offer") for o in offers), geo, ctx),
        *_from_legs(watch, legs, geo, ctx),
    ]
    rated = []
    for trip in trips:
        place = geo.place(trip.out.origin, trip.out.dest)
        assert place is not None
        full = ctx.with_bridge(ctx.with_travel(trip))
        rated.append(replace(full, band=place.band.name, deal=engine.rate(full, place.band.penalise)))
    return prune(rated, ctx.config.bridge_boost, cap=cap)


def _fits(watch: Watch, band: Band, out: Journey, ret: Journey, ctx: EngineContext, kind: str) -> Trip | None:
    out_date, ret_date = out.first.dep_date, ret.last.dep_date
    nights = (ret_date - out_date).days
    if out_date < ctx.today or (out_date - ctx.today).days > ctx.config.horizon_days:
        return None
    low, high = band.nights()
    if not low <= nights <= high or (band.weekend and not contains_saturday(out_date, ret_date)):
        return None
    if kind != "offer" and max(out.stops, ret.stops) > band.max_stops:
        return None
    cost = ctx.cost(out, ret)
    if not band.allows(nights, cost.days):
        return None
    limit = watch.limit_for(out.origin, ret.dest)
    if sum((j.price for j in (out, ret)), Decimal(0)) > limit:
        return None
    warnings: tuple[str, ...] = (SELF_TRANSFER_WARNING,) if out.self_transfer or ret.self_transfer else ()
    if any(x.separate_tickets for x in (*out.legs, *ret.legs)):
        warnings += (KIWI_WARNING,)
    return Trip(out, ret, cost, nights, "", limit, warnings, kind=kind)  # type: ignore[arg-type]


def _wanted(watch: Watch, dest: str) -> bool:
    return dest not in watch.origins and (watch.dests is None or dest in watch.dests)


def _from_pairs(watch: Watch, pairs: Iterable[tuple[Leg, Leg, str]], geo: Geography, ctx: EngineContext) -> list[Trip]:
    found = []
    for out, back, kind in pairs:
        place = geo.place(out.origin, out.dest) if _wanted(watch, out.dest) else None
        if place is None:
            continue
        trip = _fits(watch, place.band, Journey((out,)), Journey((back,)), ctx, kind)
        if trip:
            found.append(trip)
    return found


def _from_legs(watch: Watch, legs: Sequence[Leg], geo: Geography, ctx: EngineContext) -> list[Trip]:
    homes = {*watch.origins, *watch.far_origins}
    outs: dict[str, dict[date, list[Leg]]] = defaultdict(lambda: defaultdict(list))
    rets: dict[str, dict[date, list[Leg]]] = defaultdict(lambda: defaultdict(list))
    for leg in legs:
        if leg.origin in homes and _wanted(watch, leg.dest) and leg.dest not in homes:
            outs[leg.dest][leg.dep_date].append(leg)
        elif leg.dest in homes and _wanted(watch, leg.origin) and leg.origin not in homes:
            rets[leg.origin][leg.dep_date].append(leg)
    found = []
    for dest, days in outs.items():
        back_days = {d: sorted(x, key=lambda leg: leg.price)[:2] for d, x in rets.get(dest, {}).items()}
        if not back_days:
            continue
        for out_date, options in days.items():
            for out in sorted(options, key=lambda leg: leg.price)[:2]:
                place = geo.place(out.origin, dest)
                if place is None:
                    continue
                low, high = place.band.nights()
                for nights in range(low, high + 1):
                    for back in back_days.get(out_date + timedelta(days=nights), ()):
                        other = geo.place(back.dest, dest)
                        if other is None or other.band.name != place.band.name:
                            continue
                        trip = _fits(watch, place.band, Journey((out,)), Journey((back,)), ctx, "legs")
                        if trip:
                            found.append(trip)
    return found


def prune(trips: list[Trip], bridge_boost: float = 0, *, cap: bool = True) -> list[Trip]:
    """One trip per airports and dates, then the best few per destination, band and month (a bridge counts as
    `bridge_boost` points better, so the trip around a holiday is not crowded out by plain weekends)."""
    best: dict[str, Trip] = {}
    for trip in trips:
        known = best.get(trip.key)
        if known is None or _better(trip, known):
            best[trip.key] = trip
    ordered = sorted(
        best.values(), key=lambda t: (-(t.deal.score if t.deal else 0) - (bridge_boost / 100 if t.bridge else 0), t.total, t.out_date, t.key)
    )
    kept: list[Trip] = []
    per_month: dict[tuple[str, str, int, int], int] = defaultdict(int)
    for trip in ordered:
        k = (trip.out.dest, trip.band, trip.out_date.year, trip.out_date.month)
        per_month[k] += 1
        if per_month[k] <= PER_MONTH:
            kept.append(trip)
    if not cap or len(kept) <= MAX_TRIPS:
        return kept
    # Too many: every destination keeps its best one, the rest is filled by score.
    seen: set[str] = set()
    firsts = [t for t in kept if t.out.dest not in seen and not seen.add(t.out.dest)]  # type: ignore[func-returns-value]
    chosen = {t.key for t in firsts}
    for trip in kept:
        if len(chosen) >= MAX_TRIPS:
            break
        chosen.add(trip.key)
    return [t for t in kept if t.key in chosen]


def _better(a: Trip, b: Trip) -> bool:
    """A trip with known flights beats a sweep price unless that is clearly lower."""
    if (a.kind == "offer") != (b.kind == "offer"):
        offer, known = (a, b) if a.kind == "offer" else (b, a)
        winner = known if known.total <= offer.total * BUNDLE_SLACK else offer
        return winner is a
    return (a.total, a.trip_minutes) < (b.total, b.trip_minutes)
