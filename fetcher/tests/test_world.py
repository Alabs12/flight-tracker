"""World watch: distance bands, vacation-day ranges, the three kinds of trips, pruning."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, time, timedelta
from decimal import Decimal

import pytest
from conftest import AIRPORTS, NOW, ORIGIN_TIMES
from helpers import leg, world

from flight_tracker.config import AppConfig
from flight_tracker.deals import Engine, Penalties, Prior, Stats
from flight_tracker.geo import distance_km
from flight_tracker.models import DEFAULT_BANDS, Band, Offer, OriginTimes
from flight_tracker.trips import EngineContext
from flight_tracker.world import PER_MONTH, build_world, contains_saturday, offer_legs, prune

NEAR, MID, FAR = DEFAULT_BANDS
KM = {(a, b): distance_km(AIRPORTS[a], AIRPORTS[b]) for a in AIRPORTS for b in AIRPORTS if a != b}


@pytest.fixture
def wctx() -> EngineContext:
    return EngineContext(AppConfig(), {**ORIGIN_TIMES, "ZRH": OriginTimes(after_work=time(19, 30), half_day=time(15, 30))}, AIRPORTS, NOW.date())


def engine() -> Engine:
    return Engine(prior=Prior(), penalties=Penalties(), stats=Stats(), countries={}, distances=KM)


def build(ctx, *, legs=(), bundles=(), offers=(), **kw):
    return build_world(world(**kw), list(legs), list(bundles), list(offers), ctx, engine())


def ticket(dest: str, out: str, back: str, price: float, *, origin="BSL", stops=1, dep="12:00", arr="20:00", arr_day=None, back_arr_day=None, **kw):
    a = leg(f"{origin}-{dest}", out, price / 2, dep, arr, arr_day=arr_day, stops=stops, **kw)
    b = leg(f"{dest}-{origin}", back, price / 2, dep, arr, arr_day=back_arr_day, stops=stops, **kw)
    return a, b


# --- bands -------------------------------------------------------------------------------------------


def test_bands_by_great_circle_distance():
    w = world()
    assert [w.band_for(km).name for km in (0, 2499, 2500, 5999, 6000, 19000)] == ["near", "near", "mid", "mid", "far", "far"]
    assert KM["BSL", "BUD"] < 2500 < KM["BSL", "DXB"] < 6000 < KM["BSL", "JFK"]


def test_default_bands():
    assert (NEAR.nights(), NEAR.max_stops, NEAR.penalise, NEAR.weekend) == ((2, 4), 1, True, True)
    assert (MID.nights(), MID.max_stops, MID.penalise) == ((4, 9), 1, True)
    assert (FAR.vac_min, FAR.vac_max, FAR.max_stops, FAR.penalise) == (5, 8, 2, False)


def test_far_nights_follow_from_the_vacation_days():
    assert FAR.nights() == (7, 14)  # 5 days plus one weekend ... 8 days plus the weekends around and in between
    assert FAR.search_nights() == (7, 9)  # fits from any weekday
    assert Band(name="x", vac_min=10, vac_max=10).nights() == (12, 18)
    assert FAR.model_copy(update={"nights_min": 10, "nights_max": 12}).nights() == (10, 12)  # an own range wins
    assert FAR.model_copy(update={"nights_min": 10, "nights_max": 12}).search_nights() == (10, 12)


@pytest.mark.parametrize(("days", "ok"), [(4.5, False), (5, True), (6.5, True), (8, True), (8.5, False)])
def test_far_vacation_days_are_a_range(days, ok):
    assert FAR.allows(9, days) is ok


def test_near_and_mid_have_no_vacation_range_by_default():
    assert NEAR.allows(3, 0) and NEAR.allows(3, 4) and MID.allows(9, 8)
    assert not MID.model_copy(update={"vac_max": 3}).allows(9, 4) and not MID.model_copy(update={"vac_min": 2}).allows(5, 1)
    assert not NEAR.allows(5, 0) and not NEAR.allows(1, 0)


def test_borders_are_editable():
    w = world(bands=[Band(name="a", to_km=1000, nights_min=1, nights_max=2), Band(name="b", nights_min=3, nights_max=3)])
    assert [w.band_for(km).name for km in (999, 1000)] == ["a", "b"]


def test_extra_origins_are_off_by_default_and_count_for_every_band_but_the_nearest():
    assert world().origins_for(FAR) == ["BSL", "SXB", "FKB"]
    w = world(far_origins=["FRA"])
    assert w.origins_for(FAR) == w.origins_for(MID) == ["BSL", "SXB", "FKB", "FRA"]
    assert w.origins_for(w.sorted_bands()[0]) == ["BSL", "SXB", "FKB"]  # Europe stays local
    only = world(far_origins=["FRA"], bands=[FAR])
    assert only.origins_for(FAR) == ["BSL", "SXB", "FKB", "FRA"]  # a single band is not "the nearest"


# --- rules in the engine -----------------------------------------------------------------------------


def test_far_trips_outside_five_to_eight_vacation_days_are_not_shown(wctx):
    # Saturday 6 March 2027 to ...
    trips = build(
        wctx,
        bundles=[
            ticket("BKK", "2027-03-06", "2027-03-13", 700, arr_day="2027-03-07", back_arr_day="2027-03-14"),  # 5 days
            ticket("BKK", "2027-03-06", "2027-03-17", 710, arr_day="2027-03-07", back_arr_day="2027-03-18"),  # 9 days
            ticket("BKK", "2027-03-05", "2027-03-16", 720, arr_day="2027-03-06", back_arr_day="2027-03-17"),  # 9 days
            ticket("BKK", "2027-03-06", "2027-03-15", 730, arr_day="2027-03-07", back_arr_day="2027-03-16"),  # 7 days
            ticket("BKK", "2027-03-06", "2027-03-10", 500, arr_day="2027-03-07", back_arr_day="2027-03-11"),  # 4 nights
        ],
    )
    assert sorted((t.total, t.vacation.days) for t in trips) == [(700, 5), (730, 7)]


def test_far_trips_have_no_vacation_penalty_mid_trips_do(wctx):
    far, mid = (
        build(wctx, bundles=[ticket(d, "2027-03-06", "2027-03-13", 400, arr_day="2027-03-07", back_arr_day="2027-03-14")])[0] for d in ("BKK", "DXB")
    )
    assert (far.band, far.vacation.days, far.deal.penalty) == ("far", 5, 0)
    assert (mid.band, mid.vacation.days, mid.deal.penalty) == ("mid", 5, 50)


def test_a_public_holiday_saves_a_day(wctx):
    """Easter Monday 29 March 2027."""
    (trip,) = build(wctx, bundles=[ticket("BKK", "2027-03-25", "2027-04-02", 700, arr_day="2027-03-26", back_arr_day="2027-04-03")])
    assert trip.nights == 8 and trip.vacation.days == 5  # Thu, (Good Friday), (Monday), Tue, Wed, Thu, Fri


def test_stops_per_band(wctx):
    def count(dest, stops):
        return len(build(wctx, bundles=[ticket(dest, "2027-03-06", "2027-03-13", 400, stops=stops, arr_day="2027-03-07", back_arr_day="2027-03-14")]))

    assert [count("BKK", s) for s in (0, 1, 2, 3)] == [1, 1, 1, 0]
    assert [count("DXB", s) for s in (0, 1, 2)] == [1, 1, 0]


def test_near_means_a_weekend_of_two_to_four_nights(wctx):
    dates = [
        ("2027-02-05", "2027-02-07"),
        ("2027-02-04", "2027-02-08"),
        ("2027-02-01", "2027-02-04"),
        ("2027-02-05", "2027-02-06"),
        ("2027-02-04", "2027-02-09"),
    ]
    trips = build(wctx, bundles=[ticket("BUD", a, b, 100, stops=0) for a, b in dates])
    assert {(str(t.out_date), t.nights) for t in trips} == {("2027-02-05", 2), ("2027-02-04", 4)}
    assert contains_saturday(date(2027, 2, 6), date(2027, 2, 8)) and not contains_saturday(date(2027, 2, 7), date(2027, 2, 12))


def test_the_whole_year_is_searched_whatever_the_dates_of_the_watch(wctx):
    far_away = NOW.date() + timedelta(days=350)
    back = far_away + timedelta(days=8)
    args = ("BKK", str(far_away), str(back), 700)
    kw = dict(arr_day=str(far_away + timedelta(days=1)), back_arr_day=str(back + timedelta(days=1)))
    assert len(build(wctx, bundles=[ticket(*args, **kw)], date_to=None)) == len(build(wctx, bundles=[ticket(*args, **kw)]))
    assert build(wctx, bundles=[ticket("BKK", "2026-11-20", "2026-11-28", 1)]) == []  # yesterday's flights are gone


def test_long_haul_from_zurich_only_when_switched_on(wctx):
    z = ticket("BKK", "2027-03-06", "2027-03-13", 600, origin="ZRH", arr_day="2027-03-07", back_arr_day="2027-03-14")
    assert build(wctx, bundles=[z]) == []
    assert len(build(wctx, bundles=[z], far_origins=["ZRH"])) == 1
    assert build(wctx, bundles=[ticket("BUD", "2027-02-05", "2027-02-07", 60, origin="ZRH", stops=0)], far_origins=["ZRH"]) == []


def test_no_price_limit_by_default_but_an_own_one_works(wctx):
    b = [ticket("JFK", "2027-03-06", "2027-03-13", 2400, arr_day="2027-03-06", back_arr_day="2027-03-14")]
    assert len(build(wctx, bundles=b)) == 1 and build(wctx, bundles=b, max_price_eur=2000) == []


# --- the three kinds ---------------------------------------------------------------------------------


def test_one_way_flights_we_store_anyway_become_trips(wctx):
    legs = [
        leg("BSL-BUD", "2027-02-05", 25, "20:35", "22:20"),
        leg("BUD-FKB", "2027-02-07", 30, "18:00", "19:50"),
        leg("BUD-BSL", "2027-02-12", 5, "18:00", "19:50"),
    ]
    (trip,) = build(wctx, legs=legs)
    assert (trip.kind, trip.total, trip.open_jaw, trip.band) == ("legs", 55, True, "near")


def test_return_tickets_only_exist_as_a_whole(wctx):
    a, b = ticket("BUD", "2027-02-05", "2027-02-07", 100, stops=0)
    other = leg("BUD-BSL", "2027-02-08", 10, "18:00", "19:50")
    trips = build(wctx, bundles=[(a, b)], legs=[other])
    assert [(t.kind, t.total) for t in trips] == [("bundle", 100)]


def offer(dest="BKK", out="2027-03-06", back="2027-03-13", price=600, **kw):
    base = dict(task_key="kiwi:sweep:far:0:x:2027-03-01", origin="BSL", dest=dest, dep_date=date.fromisoformat(out), dep_time=time(12, 35),
                ret_date=date.fromisoformat(back), ret_time=time(11, 0), nights=7, price_eur=Decimal(price))  # fmt: skip
    return Offer(**{**base, **kw})


def test_sweep_price_becomes_a_trip_without_flights(wctx):
    (trip,) = build(wctx, offers=[offer()])
    assert (trip.kind, trip.total, trip.minutes, trip.key) == ("offer", 600, None, "BSL-BKK:2027-03-06|BKK-BSL:2027-03-13")
    out, back = offer_legs(offer(price=601), wctx)
    assert out.price + back.price == 601
    assert out.arr_date == date(2027, 3, 7) and back.arr_date == date(2027, 3, 13)  # estimated with a connection


def test_a_known_ticket_replaces_the_sweep_price_of_the_same_dates(wctx):
    t = ticket("BKK", "2027-03-06", "2027-03-13", 620, arr_day="2027-03-07", back_arr_day="2027-03-14")
    assert [(x.kind, x.total) for x in build(wctx, offers=[offer()], bundles=[t])] == [("bundle", 620)]  # 3 % dearer
    dear = ticket("BKK", "2027-03-06", "2027-03-13", 700, arr_day="2027-03-07", back_arr_day="2027-03-14")
    assert [(x.kind, x.total) for x in build(wctx, offers=[offer()], bundles=[dear])] == [("offer", 600)]


def test_best_deal_first_and_only_the_best_few_per_place_and_month(wctx):
    many = [offer(out=str(date(2027, 3, d)), back=str(date(2027, 3, d + 7)), price=600 + d) for d in range(1, 20)]
    trips = build(wctx, offers=[*many, offer("JFK", price=400), offer(out="2027-05-08", back="2027-05-15", price=650)])
    march = [t for t in trips if t.out.dest == "BKK" and t.out_date.month == 3]
    assert len(march) == PER_MONTH and [t.total for t in march] == [601, 602, 603]
    assert trips[0].out.dest == "JFK" and [t.deal.score for t in trips] == sorted((t.deal.score for t in trips), reverse=True)


def test_every_destination_survives_the_cap(wctx, monkeypatch):
    import flight_tracker.world as w

    monkeypatch.setattr(w, "MAX_TRIPS", 2)
    trips = build(wctx, offers=[offer(price=300), offer(out="2027-04-10", back="2027-04-17", price=310), offer("JFK", price=1900)])
    assert {t.out.dest for t in trips} == {"BKK", "JFK"} and len(trips) == 2
    assert prune([]) == []


def test_travel_time_and_overnight_layovers_are_measured(wctx):
    a, b = ticket("BKK", "2027-03-06", "2027-03-13", 600, arr_day="2027-03-07", back_arr_day="2027-03-14")
    (known,) = build(wctx, bundles=[(replace(a, duration_min=900), replace(b, duration_min=800, overnight_layover=True))])
    assert known.minutes == 1700 and known.overnight_layover and known.deal.penalty == 20
    (clocked,) = build(wctx, bundles=[(a, b)])
    assert clocked.minutes == (32 - 6) * 60 + (32 + 6) * 60  # 12:00 to 20:00 the next day, time zones respected
    assert wctx.best_minutes([a, b], {"BSL"}) == {"BKK": clocked.minutes}
