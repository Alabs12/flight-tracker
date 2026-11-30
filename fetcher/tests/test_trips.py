from datetime import date
from decimal import Decimal

import pytest
from helpers import FRI_MON, FRI_SUN, THU_SUN, explore, leg, tunisia

from flight_tracker.models import Pattern, Watch
from flight_tracker.trips import SELF_TRANSFER_WARNING, build_trips, matches_pattern

# --- patterns ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "out", "ret", "ok"),
    [
        (FRI_SUN, "2027-02-05", "2027-02-07", True),
        (FRI_SUN, "2027-02-05", "2027-02-14", False),  # Sunday of the NEXT week
        (FRI_SUN, "2027-02-04", "2027-02-07", False),
        (THU_SUN, "2027-02-04", "2027-02-07", True),
        (FRI_MON, "2027-02-05", "2027-02-08", True),
        (FRI_MON, "2027-02-05", "2027-02-07", False),
        (Pattern(name="custom", nights_min=3, nights_max=7, depart="any"), "2027-02-03", "2027-02-06", True),
        (Pattern(name="custom", nights_min=3, nights_max=7, depart="any"), "2027-02-03", "2027-02-05", False),
        (Pattern(name="long", out_dow=[5], ret_dow=[7], nights_min=9, nights_max=9), "2027-02-05", "2027-02-14", True),
        (Pattern(name="watch nights", depart="any"), "2027-02-03", "2027-02-06", True),
        (Pattern(name="watch nights", depart="any"), "2027-02-03", "2027-02-10", False),
    ],
)
def test_pattern_matching(pattern, out, ret, ok):
    assert matches_pattern(pattern, explore(), date.fromisoformat(out), date.fromisoformat(ret)) is ok


def test_after_work_pattern_rejects_early_flights(ctx):
    back = leg("DUB-BSL", "2027-02-07", 20, "19:00", "22:00")
    early, late = leg("BSL-DUB", "2027-02-05", 10, "09:00", "10:00"), leg("BSL-DUB", "2027-02-05", 40, "20:00", "21:00")
    trips = build_trips(explore(), [early, late, back], ctx)
    assert [x.total for x in trips] == [Decimal(60)]
    assert trips[0].vacation.days == 0


def test_half_day_pattern(ctx):
    half = Pattern(name="half", out_dow=[5], ret_dow=[7], depart="half_day")
    legs = [leg("BSL-DUB", "2027-02-05", 10, "14:30", "16:00"), leg("DUB-BSL", "2027-02-07", 20, "19:00", "22:00")]
    assert build_trips(explore(), legs, ctx) == []
    trips = build_trips(explore(patterns=[half]), legs, ctx)
    assert [x.vacation.days for x in trips] == [0.5]


def test_departure_time_does_not_matter_on_a_holiday(ctx):
    legs = [leg("BSL-DUB", "2027-03-26", 10, "07:00", "08:00"), leg("DUB-BSL", "2027-03-28", 20, "19:00", "22:00")]  # Good Friday
    trips = build_trips(explore(), legs, ctx)
    assert [x.vacation.days for x in trips] == [0]


def test_disabled_patterns_are_ignored_and_none_means_nights_range(ctx):
    off = FRI_SUN.model_copy(update={"enabled": False})
    legs = [leg("BSL-DUB", "2027-02-06", 10, "09:00", "10:00"), leg("DUB-BSL", "2027-02-08", 20, "19:00", "22:00")]
    assert build_trips(explore(patterns=[off, THU_SUN]), legs, ctx) == []
    assert len(build_trips(explore(patterns=[off], nights_min=2, nights_max=2), legs, ctx)) == 1


def test_max_vacation_days_per_watch_and_per_pattern(ctx):
    legs = [leg("BSL-DUB", "2027-02-05", 10, "19:00", "20:00"), leg("DUB-BSL", "2027-02-08", 20, "19:00", "22:00")]  # costs Monday
    assert len(build_trips(explore(), legs, ctx)) == 1
    assert build_trips(explore(max_vacation_days=0.5), legs, ctx) == []
    strict = FRI_MON.model_copy(update={"max_vacation_days": 0.5})
    assert build_trips(explore(patterns=[strict]), legs, ctx) == []


# --- Explore -----------------------------------------------------------------------------------------


def test_explore_is_sorted_cheapest_first_and_limited(ctx):
    legs = [
        leg("BSL-DUB", "2027-02-05", 60, "19:00", "20:00"), leg("DUB-BSL", "2027-02-07", 50, "19:00", "22:00"),
        leg("BSL-BUD", "2027-02-05", 30, "19:00", "20:00"), leg("BUD-BSL", "2027-02-07", 25, "19:00", "22:00"),
        leg("BSL-BCN", "2027-02-05", 300, "19:00", "20:00"), leg("BCN-BSL", "2027-02-07", 50, "19:00", "22:00"),
    ]  # fmt: skip
    trips = build_trips(explore(), legs, ctx)
    assert [(x.out.dest, x.total) for x in trips] == [("BUD", Decimal(55)), ("DUB", Decimal(110))]


def test_explore_may_return_to_another_home_airport(ctx):
    legs = [
        leg("FKB-STN", "2027-02-05", 20, "21:55", "22:25"),
        leg("STN-FKB", "2027-02-07", 90, "19:00", "21:30"),
        leg("STN-BSL", "2027-02-07", 25, "19:00", "21:40"),
    ]
    best = build_trips(explore(), legs, ctx)[0]
    assert (best.out.origin, best.ret.dest, best.total, best.open_jaw) == ("FKB", "BSL", Decimal(45), True)


def test_explore_dests_filter_and_home_airports_are_no_destination(ctx):
    legs = [
        leg("BSL-DUB", "2027-02-05", 10, "19:00", "20:00"), leg("DUB-BSL", "2027-02-07", 10, "19:00", "20:00"),
        leg("BSL-SXB", "2027-02-05", 1, "19:00", "20:00"), leg("SXB-BSL", "2027-02-07", 1, "19:00", "20:00"),
    ]  # fmt: skip
    assert {x.out.dest for x in build_trips(explore(), legs, ctx)} == {"DUB"}
    assert build_trips(explore(dests=["BUD"]), legs, ctx) == []


def test_connecting_fares_need_max_stops(ctx):
    legs = [leg("BSL-DUB", "2027-02-05", 10, "19:00", "23:00", stops=1), leg("DUB-BSL", "2027-02-07", 10, "19:00", "20:00")]
    assert build_trips(explore(max_stops=0), legs, ctx) == []
    assert len(build_trips(explore(max_stops=1), legs, ctx)) == 1


def test_unknown_flight_time_is_rejected_by_after_work_but_time_filtered_fare_is_fine(ctx):
    back = leg("DUB-BSL", "2027-02-07", 20)
    assert build_trips(explore(), [leg("BSL-DUB", "2027-02-05", 10), back], ctx) == []
    trips = build_trips(explore(), [leg("BSL-DUB", "2027-02-05", 10, not_before="18:00"), back], ctx)
    assert [x.vacation.days for x in trips] == [0]


# --- Tunisia -----------------------------------------------------------------------------------------


def test_tunisia_open_jaw_both_ends(ctx):
    legs = [leg("BSL-NBE", "2027-02-03", 32), leg("TUN-SXB", "2027-02-07", 40)]
    (trip,) = build_trips(tunisia(), legs, ctx)
    assert (trip.out.origin, trip.out.dest, trip.ret.origin, trip.ret.dest) == ("BSL", "NBE", "TUN", "SXB")
    assert trip.open_jaw and trip.total == 72 and trip.nights == 4


def test_tunisia_round_trip_is_not_open_jaw(ctx):
    (trip,) = build_trips(tunisia(), [leg("BSL-NBE", "2027-02-03", 32), leg("NBE-BSL", "2027-02-07", 43)], ctx)
    assert not trip.open_jaw


@pytest.mark.parametrize(("ret", "n"), [("2027-02-04", 0), ("2027-02-05", 1), ("2027-02-08", 1), ("2027-02-09", 0)])
def test_tunisia_nights_range_is_inclusive(ctx, ret, n):
    assert len(build_trips(tunisia(), [leg("BSL-NBE", "2027-02-03", 32), leg("NBE-BSL", ret, 43)], ctx)) == n


def test_tunisia_is_direct_only(ctx):
    assert build_trips(tunisia(), [leg("BSL-NBE", "2027-02-03", 32, stops=1), leg("NBE-BSL", "2027-02-07", 43)], ctx) == []


def test_only_if_cheap_origin_has_its_own_stricter_limit(ctx):
    legs = [leg("BSL-TUN", "2027-02-03", 50), leg("STR-TUN", "2027-02-03", 45), leg("TUN-BSL", "2027-02-07", 45), leg("TUN-STR", "2027-02-07", 40)]
    limits = {(x.out.origin, x.ret.dest): x.limit for x in build_trips(tunisia(), legs, ctx)}
    assert limits == {
        ("BSL", "BSL"): Decimal(120),
        ("BSL", "STR"): Decimal(80),  # one strict airport is enough
        ("STR", "BSL"): Decimal(80),
        ("STR", "STR"): Decimal(80),
    }


def test_origin_limit_above_the_watch_limit_does_not_raise_it():
    assert tunisia(max_price_by_origin={"STR": 500}).limit_for("STR", "STR") == 120


def test_tunisia_vacation_limit(ctx):
    legs = [leg("BSL-NBE", "2027-02-05", 30, "19:00", "21:00"), leg("NBE-BSL", "2027-02-08", 30, "15:00", "17:00")]
    assert len(build_trips(tunisia(max_vacation_days=1), legs, ctx)) == 1
    assert build_trips(tunisia(max_vacation_days=0.5), legs, ctx) == []


def test_date_window_and_past_departures(ctx):
    legs = [leg("BSL-NBE", "2027-02-03", 32), leg("NBE-BSL", "2027-02-07", 43), leg("BSL-NBE", "2026-11-25", 1), leg("NBE-BSL", "2026-11-28", 1)]
    assert len(build_trips(tunisia(), legs, ctx)) == 1
    assert build_trips(tunisia(date_from=date(2027, 2, 4)), legs, ctx) == []
    assert build_trips(tunisia(date_to=date(2027, 2, 2)), legs, ctx) == []


def test_same_trip_keeps_only_useful_variants(ctx):
    """Dearer AND more vacation is dropped; dearer but less vacation stays."""
    back = leg("NBE-BSL", "2027-02-07", 20, "15:00", "17:00")
    legs = [
        leg("BSL-NBE", "2027-02-04", 30, "08:00", "10:00"),
        leg("BSL-NBE", "2027-02-04", 45, "19:00", "21:00"),
        leg("BSL-NBE", "2027-02-04", 50, "09:00", "11:00"),
        back,
    ]
    trips = build_trips(tunisia(), legs, ctx)
    assert [(x.total, x.vacation.days) for x in trips] == [(Decimal(50), 2), (Decimal(65), 1)]


def test_expensive_dates_stay_visible_for_the_heatmap(ctx):
    legs = [leg("BSL-NBE", "2027-07-03", 300), leg("NBE-BSL", "2027-07-07", 300)]
    assert len(build_trips(tunisia(), legs, ctx)) == 1


def test_trip_key_does_not_depend_on_flight_details_or_price(ctx):
    a = build_trips(tunisia(), [leg("BSL-NBE", "2027-02-03", 32), leg("NBE-BSL", "2027-02-07", 43)], ctx)[0]
    b = build_trips(tunisia(), [leg("BSL-NBE", "2027-02-03", 30, "08:35", "10:55"), leg("NBE-BSL", "2027-02-07", 43)], ctx)[0]
    assert a.key == b.key == "BSL-NBE:2027-02-03|NBE-BSL:2027-02-07"


# --- self-transfer -----------------------------------------------------------------------------------


def hub_watch(**kw) -> Watch:
    return explore(max_stops=1, **kw)


OUT1 = leg("FKB-STN", "2027-02-05", 15, "19:00", "19:30")
OUT2 = leg("STN-DUB", "2027-02-06", 15, "08:00", "09:15")
BACK1 = leg("DUB-STN", "2027-02-07", 15, "09:00", "10:20")
BACK2 = leg("STN-FKB", "2027-02-07", 20, "19:50", "22:15")


def test_self_transfer_via_hub_with_warning(ctx):
    trips = build_trips(hub_watch(), [OUT1, OUT2, BACK1, BACK2], ctx)
    dub = [x for x in trips if x.out.dest == "DUB"]
    assert len(dub) == 1
    trip = dub[0]
    assert trip.total == 65 and trip.self_transfer and trip.stops == 1
    assert trip.warnings == (SELF_TRANSFER_WARNING,)
    assert "separate tickets" in trip.warnings[0]
    assert trip.key == "FKB-STN:2027-02-05,STN-DUB:2027-02-06|DUB-STN:2027-02-07,STN-FKB:2027-02-07"


def test_self_transfer_needs_max_stops(ctx):
    assert all(not x.self_transfer for x in build_trips(explore(max_stops=0), [OUT1, OUT2, BACK1, BACK2], ctx))


def test_minimum_connection_three_hours(ctx):
    tight = leg("STN-DUB", "2027-02-05", 5, "22:29", "23:40")  # 2h59 after 19:30
    enough = leg("STN-DUB", "2027-02-05", 5, "22:30", "23:45")
    assert not [x for x in build_trips(hub_watch(), [OUT1, tight, BACK1, BACK2], ctx) if x.out.dest == "DUB"]
    assert [x for x in build_trips(hub_watch(), [OUT1, enough, BACK1, BACK2], ctx) if x.out.dest == "DUB"]


def test_stopover_up_to_48_hours_is_a_setting(ctx):
    long_watch = hub_watch(patterns=[Pattern(name="long", depart="any", nights_min=2, nights_max=6)], max_vacation_days=None)
    late = leg("STN-DUB", "2027-02-07", 5, "19:30", "20:45")  # exactly 48h
    too_late = leg("STN-DUB", "2027-02-07", 5, "19:31", "20:46")
    back1, back2 = leg("DUB-STN", "2027-02-09", 5, "09:00", "10:20"), leg("STN-FKB", "2027-02-09", 5, "19:50", "22:15")
    has = lambda legs, w=long_watch: any(x.out.dest == "DUB" for x in build_trips(w, legs, ctx))  # noqa: E731
    assert has([OUT1, late, back1, back2])
    assert not has([OUT1, too_late, back1, back2])
    assert not has([OUT1, late, back1, back2], long_watch.model_copy(update={"max_stopover_hours": 24}))


def test_self_transfer_must_beat_the_direct_price(ctx):
    direct = [leg("FKB-DUB", "2027-02-05", 30, "19:00", "20:00"), leg("DUB-FKB", "2027-02-07", 30, "19:00", "22:00")]
    trips = [x for x in build_trips(hub_watch(), [OUT1, OUT2, BACK1, BACK2, *direct], ctx) if x.out.dest == "DUB"]
    assert all(not x.self_transfer for x in trips) and trips[0].total == 60


def test_mixed_direct_out_and_self_transfer_back(ctx):
    direct_out = leg("FKB-DUB", "2027-02-05", 20, "19:00", "20:00")
    trips = [x for x in build_trips(hub_watch(), [direct_out, BACK1, BACK2], ctx) if x.out.dest == "DUB"]
    assert [x.total for x in trips] == [Decimal(55)]
    assert not trips[0].out.self_transfer and trips[0].ret.self_transfer


def test_self_transfer_over_budget_is_not_shown(ctx):
    assert not [x for x in build_trips(hub_watch(max_price_eur=60), [OUT1, OUT2, BACK1, BACK2], ctx) if x.out.dest == "DUB"]


def test_minimum_time_at_destination(ctx):
    late = leg("STN-DUB", "2027-02-06", 5, "23:00", "23:59")
    assert not [x for x in build_trips(hub_watch(), [OUT1, late, BACK1, BACK2], ctx) if x.out.dest == "DUB"]


def test_unknown_arrival_is_assumed_late(ctx):
    vague = leg("FKB-STN", "2027-02-05", 15, not_before="19:00")
    same_evening = leg("STN-DUB", "2027-02-05", 5, "23:30", "23:59")
    assert not [x for x in build_trips(hub_watch(), [vague, same_evening, BACK1, BACK2], ctx) if x.out.dest == "DUB"]
    assert [x for x in build_trips(hub_watch(), [vague, OUT2, BACK1, BACK2], ctx) if x.out.dest == "DUB"]


# --- connecting fares (Kiwi, Google) -----------------------------------------------------------------


def test_connecting_trip_must_beat_the_nonstop_one(ctx):
    nonstop = [leg("BSL-BCN", "2027-02-05", 40, "19:15", "21:00"), leg("BCN-BSL", "2027-02-07", 40, "11:25", "13:15")]
    via = leg("BSL-BCN", "2027-02-05", 45, "18:30", "23:30", stops=1)
    trips = build_trips(explore(max_stops=1), [*nonstop, via], ctx)
    assert [t.total for t in trips] == [80]
    cheap_via = leg("BSL-BCN", "2027-02-05", 20, "18:30", "23:30", stops=1)
    assert build_trips(explore(max_stops=1), [*nonstop, cheap_via], ctx)[0].total == 60
    assert [t.total for t in build_trips(explore(max_stops=0), [*nonstop, cheap_via], ctx)] == [80]


def test_kiwi_combination_is_marked(ctx):
    from dataclasses import replace

    out = replace(leg("BSL-TNG", "2027-02-05", 50, "19:15", "06:40", arr_day="2027-02-06", stops=1, source="kiwi"), separate_tickets=True)
    back = leg("TNG-BSL", "2027-02-07", 50, "12:00", "20:00", stops=1, source="kiwi")
    (trip,) = build_trips(explore(max_stops=1), [out, back], ctx)
    assert trip.separate_tickets and not trip.self_transfer and "Kiwi.com" in trip.warnings[0] and trip.stops == 1
