from __future__ import annotations

from datetime import date, time
from decimal import Decimal
from itertools import count

from flight_tracker.models import DEFAULT_BANDS, Fare, Pattern, Watch
from flight_tracker.trips import Leg

_ids = count(1)


def t(text: str | None) -> time | None:
    return time.fromisoformat(text) if text else None


def leg(
    route: str,
    day: str,
    price: float,
    dep: str | None = None,
    arr: str | None = None,
    *,
    arr_day: str | None = None,
    not_before: str | None = None,
    stops: int = 0,
    source: str = "ryanair",
    id: int | None = None,
    **kw,
) -> Leg:
    origin, dest = route.split("-")
    return Leg(
        id=id or next(_ids), origin=origin, dest=dest, dep_date=date.fromisoformat(day), price=Decimal(str(price)), dep_time=t(dep),
        dep_not_before=t(not_before), arr_date=date.fromisoformat(arr_day or day) if arr else None, arr_time=t(arr), stops=stops, source=source, **kw,
    )  # fmt: skip


def fare(route: str, day: str, price: float, slot: str = "@1000", source: str = "ryanair", **kw) -> Fare:
    origin, dest = route.split("-")
    if slot.startswith("@"):
        kw.setdefault("dep_time", time(int(slot[1:3]), int(slot[3:5])))
    return Fare(origin=origin, dest=dest, dep_date=date.fromisoformat(day), price_eur=Decimal(str(price)), source=source, slot=slot, **kw)


FRI_SUN = Pattern(name="Fri→Sun", out_dow=[5], ret_dow=[7])
THU_SUN = Pattern(name="Thu→Sun", out_dow=[4], ret_dow=[7])
FRI_MON = Pattern(name="Fri→Mon", out_dow=[5], ret_dow=[1])


def tunisia(**kw) -> Watch:
    base = dict(id=1, name="Tunisia", mode="tunisia", origins=["BSL", "SXB", "FKB", "STR"], dests=["TUN", "NBE", "MIR"],
                nights_min=2, nights_max=5, max_price_eur=120, max_price_by_origin={"STR": 80}, alert_below_eur=100)  # fmt: skip
    return Watch(**{**base, **kw})


def world(**kw) -> Watch:
    base = dict(
        id=3,
        name="World",
        mode="world",
        origins=["BSL", "SXB", "FKB"],
        max_price_eur=10000,
        max_stops=2,
        nights_min=2,
        nights_max=14,
        bands=DEFAULT_BANDS,
    )
    return Watch(**{**base, **kw})


def explore(**kw) -> Watch:
    base = dict(id=2, name="Weekend", mode="explore", origins=["BSL", "SXB", "FKB"], patterns=[FRI_SUN, THU_SUN, FRI_MON],
                max_vacation_days=1, max_price_eur=120, nights_min=1, nights_max=4)  # fmt: skip
    return Watch(**{**base, **kw})
