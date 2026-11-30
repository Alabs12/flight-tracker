"""2027: Fri 2027-02-05 and Mon 2027-02-08 are normal working days; Good Friday is 2027-03-26."""

from datetime import date, time

import pytest
from conftest import ORIGIN_TIMES
from helpers import t

from flight_tracker.vacation import VacationRules, is_working_day, vacation_cost


def cost(out: str, ret: str, dep: str | None = "18:30", arr: str | None = "22:00", *, origin="BSL", not_before=None, arr_day=None):
    return vacation_cost(
        out_date=date.fromisoformat(out), out_time=t(dep), out_not_before=t(not_before), ret_date=date.fromisoformat(ret),
        ret_arr_date=date.fromisoformat(arr_day) if arr_day else None, ret_arr_time=t(arr), times=ORIGIN_TIMES[origin], rules=VacationRules(),
    )  # fmt: skip


def test_fri_evening_to_sunday_is_free():
    assert cost("2027-02-05", "2027-02-07").days == 0


def test_thursday_evening_to_sunday_costs_friday():
    assert cost("2027-02-04", "2027-02-07").days == 1


def test_fri_evening_to_monday_evening_costs_monday():
    assert cost("2027-02-05", "2027-02-08").days == 1


@pytest.mark.parametrize(("arrival", "days"), [("09:59", 0.5), ("10:00", 0.5), ("10:01", 1), ("23:00", 1)])
def test_monday_return_arrival_decides_half_or_full_day(arrival, days):
    assert cost("2027-02-05", "2027-02-08", arr=arrival).days == days


@pytest.mark.parametrize(("dep", "days"), [("18:00", 0), ("17:59", 0.5), ("14:00", 0.5), ("13:59", 1), ("06:00", 1)])
def test_departure_thresholds_at_basel(dep, days):
    assert cost("2027-02-05", "2027-02-07", dep=dep).days == days


def test_thresholds_are_per_origin():
    assert cost("2027-02-05", "2027-02-07", dep="18:10", origin="BSL").days == 0
    assert cost("2027-02-05", "2027-02-07", dep="18:10", origin="FKB").days == 0.5
    assert cost("2027-02-05", "2027-02-07", dep="18:30", origin="STR").days == 0.5


def test_half_day_out_plus_half_day_back():
    assert cost("2027-02-04", "2027-02-08", dep="14:30", arr="09:00").days == 0.5 + 1 + 0.5


def test_weekend_departure_is_free_at_any_hour():
    assert cost("2027-02-06", "2027-02-07", dep="06:00").days == 0


def test_full_week_counts_every_working_day_between():
    assert cost("2027-02-05", "2027-02-14").days == 5


def test_bw_holidays_are_not_working_days():
    assert not is_working_day(date(2027, 1, 6))  # Epiphany: BW, but not all of Germany
    assert not is_working_day(date(2027, 3, 26))  # Good Friday
    assert not is_working_day(date(2027, 11, 1))  # All Saints
    assert is_working_day(date(2027, 8, 16))


def test_easter_weekend_is_free():
    assert cost("2027-03-25", "2027-03-29").days == 0  # Thu evening to Easter Monday


def test_epiphany_bridge():
    assert cost("2027-01-05", "2027-01-06").days == 0  # Tue evening to Wed (holiday)


def test_unknown_departure_is_counted_as_full_day_and_flagged():
    c = cost("2027-02-05", "2027-02-07", dep=None)
    assert (c.days, c.estimated) == (1, True)


def test_lower_bound_from_time_filter_is_enough_for_after_work():
    c = cost("2027-02-05", "2027-02-07", dep=None, not_before="18:00")
    assert (c.days, c.estimated) == (0, False)
    c = cost("2027-02-05", "2027-02-07", dep=None, not_before="14:00")
    assert (c.days, c.estimated) == (0.5, True)


def test_unknown_return_time_on_a_working_day_is_flagged():
    c = cost("2027-02-05", "2027-02-08", arr=None)
    assert (c.days, c.estimated) == (1, True)
    assert cost("2027-02-05", "2027-02-07", arr=None).estimated is False


def test_landing_shortly_after_midnight_belongs_to_the_evening_before():
    assert cost("2027-02-05", "2027-02-07", arr="00:40", arr_day="2027-02-08").days == 0
    assert cost("2027-02-05", "2027-02-07", arr="06:00", arr_day="2027-02-08").days == 0.5


def test_same_day_trip_never_costs_more_than_one_day():
    assert cost("2027-02-04", "2027-02-04", dep="06:00", arr="22:00").days == 1


def test_custom_return_cutoff():
    c = vacation_cost(
        out_date=date(2027, 2, 5), out_time=time(19), out_not_before=None, ret_date=date(2027, 2, 8), ret_arr_date=date(2027, 2, 8),
        ret_arr_time=time(11), times=ORIGIN_TIMES["BSL"], rules=VacationRules(half_day_return_arrival=time(11, 30)),
    )  # fmt: skip
    assert c.days == 0.5
