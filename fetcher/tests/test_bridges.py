"""Bridge trips: BW holidays, which trips bridge them, Explore's extra search, World's extra sweeps."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import holidays
import pytest
from conftest import NOW
from helpers import FRI_SUN, explore, fare, leg
from test_alerts import trip
from test_planner import TODAY, world_tasks

from flight_tracker import db
from flight_tracker.config import AppConfig
from flight_tracker.deals import Deal
from flight_tracker.planner import bridge_windows
from flight_tracker.trips import build_trips
from flight_tracker.vacation import bridge, bw_holidays, weekday_holidays
from flight_tracker.world import PER_MONTH, prune

WEB_LIST = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "holidays.ts"

# Looked up on 2026-12-03 (kalenderpedia.de, schulferien.eu, ferienwiki.de): the days that are off in Baden-Württemberg.
CHECKED = {
    2026: "01-01 01-06 04-03 04-06 05-01 05-14 05-25 06-04 10-03 11-01 12-25 12-26",
    2027: "01-01 01-06 03-26 03-29 05-01 05-06 05-17 05-27 10-03 11-01 12-25 12-26",
    2028: "01-01 01-06 04-14 04-17 05-01 05-25 06-05 06-15 10-03 11-01 12-25 12-26",
}


def d(text: str) -> date:
    return date.fromisoformat(text)


@pytest.mark.parametrize("year", CHECKED)
def test_the_holidays_are_the_ones_looked_up(year):
    found = sorted(holidays.country_holidays("DE", subdiv="BW", years=year))
    assert [f"{x:%m-%d}" for x in found] == CHECKED[year].split()


def test_the_app_shows_the_same_holidays_with_the_same_names():
    web = dict(re.findall(r'"(\d{4}-\d{2}-\d{2})": "([^"]+)"', WEB_LIST.read_text(encoding="utf-8")))
    ours = {f"{x}": str(n) for x, n in holidays.country_holidays("DE", subdiv="BW", language="en_US", years=list(CHECKED)).items()}
    assert all(bw_holidays().get(x) == n for x, n in ours.items())  # the one the vacation math uses
    assert web == ours


def test_only_weekday_holidays_save_a_day():
    assert weekday_holidays(d("2026-10-01"), d("2026-11-02")) == []  # Unity Day on a Saturday, All Saints on a Sunday
    assert weekday_holidays(d("2027-03-25"), d("2027-03-30")) == [(d("2027-03-26"), "Good Friday"), (d("2027-03-29"), "Easter Monday")]


@pytest.mark.parametrize(
    ("out", "back", "days", "name"),
    [
        ("2027-05-05", "2027-05-09", 1, "Ascension Day"),  # Wednesday evening to Sunday: Friday is the one day
        ("2027-05-05", "2027-05-09", 0.5, "Ascension Day"),
        ("2027-05-05", "2027-05-09", 2, "Ascension Day"),
        ("2027-05-05", "2027-05-09", 0, ""),  # no vacation day at all: a long weekend, not a bridge
        ("2027-05-04", "2027-05-09", 2.5, ""),  # more than two days: a holiday trip
        ("2027-05-12", "2027-05-16", 1, ""),  # no holiday in it
        ("2027-03-25", "2027-03-30", 1, "Good Friday & Easter Monday"),
        ("2027-05-06", "2027-05-09", 1, "Ascension Day"),  # leaving on the holiday counts
        ("2026-10-02", "2026-10-05", 1, ""),  # the holiday falls on a Saturday
    ],
)
def test_which_trips_bridge_a_holiday(out, back, days, name):
    assert bridge(d(out), d(back), days) == name


def test_explore_finds_trips_around_a_holiday_that_its_patterns_miss(ctx):
    w = explore(patterns=[FRI_SUN])
    legs = [
        leg("BSL-BUD", "2027-05-05", 30, "18:30", "20:10"), leg("BUD-BSL", "2027-05-09", 30, "18:00", "19:40"),  # Ascension week
        leg("BSL-BUD", "2027-05-12", 30, "18:30", "20:10"), leg("BUD-BSL", "2027-05-16", 30, "18:00", "19:40"),  # a normal week
    ]  # fmt: skip
    trips = build_trips(w, legs, ctx)
    found = [(t.out_date, t.ret_date, t.pattern, t.vacation.days) for t in trips]
    assert found == [(d("2027-05-05"), d("2027-05-09"), "Bridge", 1.0)]
    assert ctx.with_bridge(trips[0]).bridge == "Ascension Day"
    off = replace(ctx, config=ctx.config.model_copy(update={"bridge_search": False}))
    assert build_trips(w, legs, off) == []


def test_a_bridge_may_cost_more_than_the_watch_allows_but_not_more_than_two_days(ctx):
    w = explore(patterns=[FRI_SUN], max_vacation_days=0.5)
    two = [leg("BSL-BUD", "2027-05-04", 30, "18:30", "20:10"), leg("BUD-BSL", "2027-05-07", 30, "18:00", "19:40")]  # Wed and Fri: 2 days
    three = [leg("BSL-BUD", "2027-05-03", 30, "18:30", "20:10"), leg("BUD-BSL", "2027-05-07", 30, "18:00", "19:40")]  # 3 days
    assert [t.vacation.days for t in build_trips(w, two, ctx)] == [2.0]
    assert build_trips(w, three, ctx) == []


def test_bridge_windows_start_three_days_before_and_join_easter():
    windows = bridge_windows(date(2026, 12, 3), 365)
    assert windows[:4] == [
        (d("2026-12-22"), d("2026-12-25")), (d("2026-12-29"), d("2027-01-01")), (d("2027-01-03"), d("2027-01-06")), (d("2027-03-23"), d("2027-03-29")),
    ]  # fmt: skip
    assert (d("2027-11-01") - timedelta(days=3), d("2027-11-01")) in windows
    assert all(a <= b and (b - a).days <= 7 for a, b in windows)
    assert bridge_windows(date(2027, 5, 5), 3) == [(d("2027-05-06"), d("2027-05-06"))]  # never before tomorrow


def test_world_sweeps_the_days_before_each_holiday_for_short_and_medium_trips():
    tasks = world_tasks(bridges=True)
    assert tasks and {t.key.split(":")[2] for t in tasks} == {"near", "mid"}  # holiday trips of 5 to 8 days need no bridge
    near = sorted((t for t in tasks if ":near:" in t.key), key=lambda t: t.args["date_from"])
    assert near[0].args["date_from"] == TODAY + timedelta(days=22) and near[0].args["date_to"] == d("2026-12-25")
    assert all(t.interval_h <= 24 and t.args["nights"] == (2, 4) for t in near)
    assert len({t.key for t in tasks}) == len(tasks)
    assert world_tasks(bridges=True, config=AppConfig(bridge_search=False)) == []


def rated(t, usual: float):
    pct = 1 - float(t.total) / usual
    return replace(t, deal=Deal(Decimal(str(usual)), pct, pct, Decimal(0), "deal", 1.0))


def test_a_bridge_is_not_crowded_out_of_the_world_list_by_plain_weekends():
    plain = [
        rated(replace(trip(100 + i, "BUD", out=f"2027-05-{14 + i:02d}", back=f"2027-05-{16 + i:02d}"), band="near"), 200) for i in range(PER_MONTH)
    ]
    holiday = rated(replace(trip(108, "BUD", out="2027-05-05", back="2027-05-09", vac=1.0), band="near", bridge="Ascension Day"), 200)
    assert holiday in prune([*plain, holiday], bridge_boost=10)
    assert holiday not in prune([*plain, holiday], bridge_boost=0)


def test_the_bridge_is_stored_with_the_trip(conn, ctx):
    db.upsert_fares(conn, [fare("BSL-BUD", "2027-05-05", 30, "@1830"), fare("BUD-BSL", "2027-05-09", 30, "@1800")], NOW)
    legs = db.load_legs(conn, AppConfig(), NOW)
    watch = explore(patterns=[FRI_SUN])
    trips = [ctx.with_bridge(t) for t in build_trips(watch, legs, ctx)]
    db.save_trips(conn, watch, trips, NOW)
    assert conn.execute("SELECT pattern, bridge FROM trip_cache WHERE watch_id = 2").fetchall() == [{"pattern": "Bridge", "bridge": "Ascension Day"}]
