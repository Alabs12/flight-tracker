"""Vacation-day cost of a trip, counted in half days (PLAN §6)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta
from functools import lru_cache

import holidays

from .models import OriginTimes


@lru_cache(maxsize=1)
def bw_holidays() -> holidays.HolidayBase:
    """Public holidays of Baden-Württemberg, English names. Checked for 2026 to 2028 (tests/test_bridges.py)."""
    return holidays.country_holidays("DE", subdiv="BW", language="en_US")


def weekday_holidays(first: date, last: date) -> list[tuple[date, str]]:
    """Holidays from `first` to `last` that fall on a Monday to Friday: the ones that save a vacation day."""
    days = bw_holidays()
    found = []
    day = first
    while day <= last:
        if day.weekday() < 5 and day in days:
            found.append((day, str(days.get(day))))
        day += timedelta(days=1)
    return found


def bridge(out_date: date, back: date, vacation_days: float, max_days: float = 2) -> str:
    """Holiday name(s) when a trip spans a weekday holiday and costs 0.5 to `max_days` vacation days, else "".

    "Bridge: Ascension Day + 1 vacation day" is a trip that the holiday made cheap in vacation days. A trip that
    costs no vacation day at all is a plain long weekend, one with more days a holiday trip."""
    if not 0 < vacation_days <= max_days:
        return ""
    return " & ".join(dict.fromkeys(name for _, name in weekday_holidays(out_date, back)))


def is_working_day(day: date) -> bool:
    return day.weekday() < 5 and day not in bw_holidays()


@dataclass(frozen=True)
class VacationRules:
    half_day_return_arrival: time = time(10, 0)
    night_arrival_cutoff: time = time(3, 0)


@dataclass(frozen=True)
class VacationCost:
    days: float
    estimated: bool  # True if an unknown flight time could make it cheaper


def departure_cost(clock: time | None, times: OriginTimes) -> float:
    if clock is None:
        return 1.0
    if clock >= times.after_work:
        return 0.0
    return 0.5 if clock >= times.half_day else 1.0


def vacation_cost(
    *,
    out_date: date,
    out_time: time | None,
    out_not_before: time | None,
    ret_date: date,
    ret_arr_date: date | None,
    ret_arr_time: time | None,
    times: OriginTimes,
    rules: VacationRules,
) -> VacationCost:
    """`out_not_before` is a lower bound for an unknown departure time (time-filtered query)."""
    estimated = False

    # The day Ala is back. Landing shortly after midnight still belongs to the evening before.
    back, back_time = ret_arr_date or ret_date, ret_arr_time
    if ret_arr_time is not None and back > ret_date and ret_arr_time < rules.night_arrival_cutoff:
        back, back_time = back - timedelta(days=1), time(23, 59)

    out_cost = 0.0
    if is_working_day(out_date):
        clock = out_time if out_time is not None else out_not_before
        out_cost = departure_cost(clock, times)
        estimated |= out_time is None and out_cost > 0

    ret_cost = 0.0
    if is_working_day(back):
        ret_cost = 0.5 if back_time is not None and back_time <= rules.half_day_return_arrival else 1.0
        estimated |= back_time is None

    if back <= out_date:
        return VacationCost(min(1.0, max(out_cost, ret_cost)), estimated)

    between = sum(is_working_day(out_date + timedelta(days=i)) for i in range(1, (back - out_date).days))
    return VacationCost(out_cost + between + ret_cost, estimated)
