"""Deal score: distance prior, blending, penalties, labels, grouping."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time
from decimal import Decimal

import pytest
from conftest import AIRPORTS
from helpers import leg

from flight_tracker.config import AppConfig
from flight_tracker.deals import Deal, Engine, Penalties, Prior, Sample, Stats, blend, fit_prior, group_similar, leaves_at_night, overnight
from flight_tracker.geo import distance_km
from flight_tracker.trips import Journey, Trip
from flight_tracker.vacation import VacationCost

COUNTRY = {"BCN": "ES", "BUD": "HU", "BKK": "TH", "JFK": "US", "BSL": "FR", "FKB": "DE", "NBE": "TN", "TUN": "TN"}
KM = {(a, b): distance_km(AIRPORTS[a], AIRPORTS[b]) for a in AIRPORTS for b in AIRPORTS if a != b}


def engine(stats: Stats | None = None, **kw) -> Engine:
    return Engine(prior=Prior(), penalties=Penalties(), stats=stats or Stats(), countries=COUNTRY, distances=KM, **kw)


def trip(
    total: float, dest="BCN", out="2027-02-05", back="2027-02-07", *, dep="18:30", ret_dep="18:00", vac=0.0, kind="legs", origin="BSL", **kw
) -> Trip:
    half = round(total / 2, 2)
    a = leg(f"{origin}-{dest}", out, half, dep, "20:00")
    b = leg(f"{dest}-{origin}", back, round(total - half, 2), ret_dep, "20:00")
    nights = (date.fromisoformat(back) - date.fromisoformat(out)).days
    return Trip(Journey((a,)), Journey((b,)), VacationCost(vac, False), nights, "", Decimal(10000), kind=kind, **kw)


# --- prior -------------------------------------------------------------------------------------------


def test_prior_is_a_base_plus_euros_per_km_in_each_band():
    p = Prior(base=(50, 100, 500), per_km=(0.1, 0.05, 0.02))
    assert p.price(1000) == 150 and p.price(4000) == 300 and p.price(8000) == 660
    assert [p.band(km) for km in (0, 2499, 2500, 5999, 6000, 18000)] == [0, 0, 1, 1, 2, 2]


def test_default_prior_has_sane_prices():
    """Calibrated on 2026-12-01 from 771 stored medians (docs/DECISIONS.md)."""
    p = Prior()
    assert 90 < p.price(500) < 130 and 120 < p.price(1000) < 140 and 150 < p.price(2000) < 180
    assert 200 < p.price(3000) < 260 and 440 < p.price(5000) < 500
    assert 820 < p.price(6500) < 900 and 1000 < p.price(10000) < 1060
    for a, b in ((100, 2499), (2500, 5999), (6000, 18000)):
        assert p.price(a) < p.price(b)
    assert abs(p.price(2499.9) - p.price(2500)) < 20  # no jump at the first border


def test_fit_finds_the_line_through_the_typical_prices():
    points = [(km, 60 + 0.05 * km) for km in range(200, 2400, 50)]
    points += [(km, 5000.0) for km in range(250, 2400, 400)]  # outliers do not matter
    points += [(km, 400 + 0.06 * km) for km in range(6200, 15000, 200)]
    p = fit_prior(points)
    assert p.price(1000) == pytest.approx(110, rel=0.03) and p.price(10000) == pytest.approx(1000, rel=0.02)
    assert (p.base[1], p.per_km[1]) == (Prior().base[1], Prior().per_km[1])  # nothing known: keeps its numbers


def test_fit_never_makes_farther_cheaper():
    assert fit_prior([(km, 300 - 0.05 * km) for km in range(100, 2400, 50)]).per_km[0] == 0


# --- blending ----------------------------------------------------------------------------------------


def test_without_history_the_prior_counts_alone():
    assert blend(200, None, None, 15, 7) == (200, 0.0)


@pytest.mark.parametrize(("fares", "expected", "weight"), [(0, 200, 0), (3, 180, 0.2), (15, 100, 1), (400, 100, 1)])
def test_country_and_month_take_over_with_fifteen_fares(fares, expected, weight):
    assert blend(200, Sample(100, fares), None, 15, 7) == pytest.approx((expected, weight))


def test_exact_route_takes_over_with_seven_days():
    assert blend(200, Sample(100, 400), Sample(80, 7), 15, 7) == (80, 1.0)  # both well founded: the route
    assert blend(200, Sample(100, 400), Sample(80, 3), 15, 7) == (100, 1.0)  # three days only: the country
    assert blend(200, Sample(100, 3), Sample(80, 3), 15, 7)[0] == pytest.approx(200 - 120 * 3 / 7)  # the better founded one, blended


def test_both_directions_count_and_the_thinner_one_decides():
    stats = Stats(leg_country={("ES", 2, "out"): Sample(0.6, 300), ("ES", 2, "back"): Sample(0.4, 3)})
    expected, weight = engine(stats).expected(trip(50))
    assert weight == pytest.approx(0.2)
    assert expected == pytest.approx(Prior().price(KM["BSL", "BCN"]) * (0.8 + 0.2 * 0.5))


def test_the_month_matters():
    stats = Stats(leg_country={("ES", m, d): Sample(price, 99) for m, price in ((2, 0.5), (8, 2.0)) for d in ("out", "back")})
    usual = Prior().price(KM["BSL", "BCN"])
    assert engine(stats).expected(trip(50))[0] == pytest.approx(usual / 2)
    assert engine(stats).expected(trip(50, out="2027-08-06", back="2027-08-08"))[0] == pytest.approx(usual * 2)


def test_return_tickets_compare_with_return_prices_and_legs_with_legs():
    stats = Stats(
        trip_country={("TH", 3): Sample(0.9, 40)}, trip_route={("BKK", 3): Sample(850, 9)},
        leg_country={("TH", 3, "out"): Sample(0.1, 99), ("TH", 3, "back"): Sample(0.1, 99)},
    )  # fmt: skip
    far = trip(500, "BKK", "2027-03-06", "2027-03-14", kind="bundle")
    assert engine(stats).expected(far) == (850, 1.0)
    usual = Prior().price(KM["BSL", "BKK"])
    assert engine(stats).expected(replace(far, kind="legs")) == pytest.approx((usual * 0.1, 1.0))
    assert engine(Stats(trip_country=stats.trip_country)).expected(far) == pytest.approx((usual * 0.9, 1.0))


def test_a_far_corner_of_the_country_does_not_make_the_near_one_look_cheap():
    """Both cost what their distance costs: factor 1 for Spain, so Barcelona is expected at Barcelona's price."""
    stats = Stats(trip_country={("ES", 2): Sample(1.0, 99)})
    assert engine(stats).expected(trip(50, kind="bundle"))[0] == pytest.approx(Prior().price(KM["BSL", "BCN"]))


# --- deal %, labels ----------------------------------------------------------------------------------


def flat(price: float, count: int = 99, **kw) -> Engine:
    """Everything usually costs `price`."""
    half = Sample(price / Prior().price(KM["BSL", "BCN"]), count)
    return engine(Stats(leg_country={("ES", 2, "out"): half, ("ES", 2, "back"): half}), **kw)


@pytest.mark.parametrize(
    ("price", "pct", "label"), [(120, -20, ""), (61, 39, ""), (60, 40, "deal"), (40.04, 60, "mistake"), (41, 59, "deal"), (10, 90, "mistake")]
)
def test_deal_percentage_and_labels(price, pct, label):
    deal = flat(100).rate(trip(price))
    assert (round(100 * deal.pct), deal.label) == (pct, label)
    assert deal.expected == 100 and deal.weight == 1


def test_a_mistake_fare_needs_real_data_behind_usually():
    e = flat(100, count=3)  # 20 % data, 80 % distance estimate
    cheap = e.rate(trip(20))
    assert cheap.pct > 0.6 and cheap.label == "deal"


def test_limits_are_settings():
    assert flat(100, deal_pct=30, mistake_pct=50).rate(trip(65)).label == "deal"
    assert flat(100, deal_pct=30, mistake_pct=50).rate(trip(50)).label == "mistake"


# --- Tunisia -----------------------------------------------------------------------------------------


def tunisia(route=None, month=None, legs=None, tickets=None, **prior) -> Engine:
    """With plenty of data that must not matter: everything else says about 370 euros."""
    noise = Stats(
        leg_country={("TN", 2, d): Sample(2.5, 99) for d in ("out", "back")}, trip_country={("TN", 2): Sample(2.5, 99)},
        leg_route={("BSL", "NBE", 2): Sample(185, 99), ("NBE", "BSL", 2): Sample(185, 99)}, trip_route={("NBE", 2): Sample(370, 99)},
        tunisia_route=route or {}, tunisia_month=month or {}, lowest_leg=legs or {}, lowest_ticket=tickets or {},
    )  # fmt: skip
    return engine(noise)


def test_usual_in_tunisia_is_the_median_of_stored_trips_never_the_distance():
    e = tunisia({("BSL", "NBE", 2): Sample(130, 5), ("SXB", "NBE", 2): Sample(90, 50)}, {2: Sample(110, 60)})
    for kind in ("legs", "bundle", "offer"):
        deal = e.rate(trip(122, "NBE", kind=kind))
        assert (deal.expected, round(100 * deal.pct), deal.label) == (130, 6, "")


def test_tunisia_falls_back_to_the_country_and_neighbouring_months():
    month = {2: Sample(110, 5)}
    assert tunisia({("BSL", "NBE", 2): Sample(300, 4)}, month).rate(trip(99, "NBE")).expected == 110  # four trips say nothing
    assert tunisia({("BSL", "TUN", 2): Sample(300, 9)}, month).rate(trip(99, "NBE")).expected == 110
    assert tunisia({("BSL", "NBE", 3): Sample(300, 9)}, month).rate(trip(99, "NBE")).expected == 110


def test_without_stored_trips_tunisia_has_no_usual_price():
    assert tunisia().rate(trip(20, "NBE")) is None
    assert tunisia(month={2: Sample(110, 4)}).rate(trip(20, "NBE")) is None
    assert tunisia().rate(trip(50)) is not None  # everywhere else as before


USUAL = {("BSL", "NBE", 2): Sample(130, 50)}
LEGS = {("BSL", "NBE", 2): 30.0, ("NBE", "BSL", 2): 40.0}


@pytest.mark.parametrize(("price", "label"), [(49, "mistake"), (49.10, "deal"), (52, "deal"), (78, "deal"), (79, "")])
def test_a_tunisian_mistake_fare_is_also_thirty_percent_below_the_lowest_stored(price, label):
    assert tunisia(USUAL, legs=LEGS).rate(trip(price, "NBE")).label == label


def test_lowest_stored_price_counts_tickets_and_the_month_of_each_leg():
    assert tunisia(USUAL, legs=LEGS, tickets={("BSL", "NBE", 2): 60.0}).rate(trip(45, "NBE")).label == "deal"
    assert tunisia(USUAL, tickets={("BSL", "NBE", 2): 60.0}).rate(trip(42, "NBE")).label == "mistake"
    assert tunisia(USUAL).rate(trip(10, "NBE")).label == "deal"  # nothing to compare with
    late = trip(40, "NBE", out="2027-02-27", back="2027-03-01")
    assert tunisia(USUAL, legs=LEGS).rate(late).label == "deal"  # nothing known about the way back in March
    assert tunisia(USUAL, legs={**LEGS, ("NBE", "BSL", 3): 40.0}).rate(late).label == "mistake"


# --- penalties ---------------------------------------------------------------------------------------


def test_vacation_days_cost_ten_euros_each_only_where_they_are_penalised():
    e = flat(200)
    two = trip(100, vac=2.0)
    assert e.rate(two).penalty == 20 and e.rate(two).score == pytest.approx(0.4) and e.rate(two).pct == 0.5
    assert e.rate(two, penalise_vacation=False).penalty == 0
    assert e.rate(trip(100, vac=0.5)).penalty == 5


def test_slow_trips_pay_per_hour_beyond_1_6_times_the_best_known_time():
    e = flat(200, best_minutes={"BCN": 240})
    penalty = lambda minutes: e.penalty(trip(100, minutes=minutes))  # noqa: E731
    assert penalty(240) == penalty(384) == 0  # 1.6 x 240
    assert penalty(384 + 90) == pytest.approx(12)
    assert penalty(None) == 0  # unknown is not punished
    assert engine().penalty(trip(100, minutes=5000)) == 0  # nothing to compare with


def test_overnight_layover_self_transfer_and_night_departures():
    e = flat(200)
    assert e.penalty(trip(100, overnight_layover=True)) == 20
    assert e.penalty(trip(100, dep="00:30")) == 15 and e.penalty(trip(100, dep="04:59", ret_dep="03:00")) == 30
    assert e.penalty(trip(100, dep="05:00")) == 0 and e.penalty(trip(100, dep=None)) == 0
    t = trip(100)
    hub = Journey((*t.out.legs, leg("BCN-TNG", "2027-02-06", 10, "10:00", "11:00")))
    assert e.penalty(replace(t, out=hub)) == 25
    kiwi = Journey((replace(t.out.first, separate_tickets=True),))
    assert e.penalty(replace(t, out=kiwi)) == 25
    assert e.penalty(replace(t, out=kiwi, overnight_layover=True, vacation=VacationCost(1.5, False))) == 25 + 20 + 15


def test_penalties_change_the_score_but_not_the_percentage():
    deal = flat(200).rate(trip(100, overnight_layover=True))
    assert (deal.pct, deal.score, deal.label) == (0.5, pytest.approx(0.4), "deal")


@pytest.mark.parametrize(
    ("arrives", "leaves", "expected"),
    [
        ("2027-02-05T22:00", "2027-02-06T07:00", True),
        ("2027-02-06T00:30", "2027-02-06T05:00", True),
        ("2027-02-06T00:30", "2027-02-06T04:30", False),
        ("2027-02-06T02:00", "2027-02-06T11:00", False),  # landed in the middle of the night
        ("2027-02-06T06:00", "2027-02-06T22:00", False),
        ("2027-02-06T06:00", "2027-02-07T06:00", True),
    ],
)
def test_overnight_means_the_whole_night_from_one_to_five(arrives, leaves, expected):
    assert overnight(datetime.fromisoformat(arrives), datetime.fromisoformat(leaves)) is expected


def test_night_departure():
    assert [leaves_at_night(c) for c in (time(0), time(4, 59), time(5), time(23, 59), None)] == [True, True, False, False, False]


# --- grouping ----------------------------------------------------------------------------------------


def test_similar_trips_are_one_group():
    a = trip(100, out="2027-02-05", back="2027-02-07")
    overlapping = trip(109, out="2027-02-07", back="2027-02-09")
    dearer = trip(111, out="2027-02-05", back="2027-02-07")
    later = trip(100, out="2027-02-08", back="2027-02-10")
    elsewhere = trip(100, "BUD")
    groups = group_similar([a, overlapping, dearer, later, elsewhere])
    assert groups == [[a, overlapping], [dearer], [later], [elsewhere]]
    assert group_similar([a, dearer], Decimal(11)) == [[a, dearer]]


def test_group_is_measured_from_its_best_trip_not_chained():
    chain = [trip(100 + 8 * i, out="2027-02-05", back="2027-02-09") for i in range(3)]
    assert [len(g) for g in group_similar(chain)] == [2, 1]


def test_settings_reach_the_engine():
    cfg = AppConfig.from_rows({"deal_penalties": {"vacation_day": 25}, "deal_prior": {"base": [1, 2, 3], "per_km": [0, 0, 0]}, "deal_pct": 30})
    assert (cfg.deal_penalties.vacation_day, cfg.deal_penalties.self_transfer) == (25, 25)
    assert cfg.deal_prior.price(100) == 1 and cfg.deal_pct == 30
    assert AppConfig.from_rows({"deal_prior": {"base": "x"}}).deal_prior == Prior()
    assert isinstance(flat(100).rate(trip(50)), Deal)
