"""One message per run: priority, no repeats, groups, and what it says."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from conftest import AIRPORTS
from helpers import explore, leg, tunisia, world

from flight_tracker.alerts import Pick, choose, effective_price, is_repeat, worth_a_message
from flight_tracker.config import AppConfig
from flight_tracker.db import Sent
from flight_tracker.deals import Deal
from flight_tracker.telegram import format_pick, usually
from flight_tracker.trips import Journey, Trip
from flight_tracker.vacation import VacationCost

CFG = AppConfig()
PLACES = {
    **{
        k: a.model_copy(update={"country": c})
        for k, a in AIRPORTS.items()
        for c in [{"BKK": "Thailand", "NBE": "Tunisia", "BUD": "Hungary", "JFK": "United States"}.get(k, "Spain")]
    },
}


def trip(
    total: float, dest="BUD", out="2027-02-05", back="2027-02-07", *, usual: float | None = None, vac=0.0, kind="legs", label=None, score=None, **kw
) -> Trip:
    half = Decimal(str(round(total / 2, 2)))
    a = leg(f"BSL-{dest}", out, float(half), "18:30", "20:10", carrier="W6")
    b = leg(f"{dest}-BSL", back, float(Decimal(str(total)) - half), "18:00", "19:40", carrier="U2")
    deal = None
    if usual is not None:
        pct = 1 - total / usual
        lab = label if label is not None else "mistake" if pct >= 0.6 else "deal" if pct >= 0.4 else ""
        deal = Deal(Decimal(str(usual)), pct, pct if score is None else score, Decimal(0), lab, 1.0)
    nights = (date.fromisoformat(back) - date.fromisoformat(out)).days
    return Trip(Journey((a,)), Journey((b,)), VacationCost(vac, False), nights, "", Decimal(10000), kind=kind, deal=deal, **kw)


def picked(*watches, sent=()) -> tuple[str, Decimal] | None:
    p = choose(watches, list(sent), CFG)
    return (p.kind, p.trip.total) if p else None


TUN = (tunisia(), [trip(70, "NBE", vac=1.0, usual=100)])
MISTAKE = trip(60, "JFK", usual=600)
WORLD = trip(500, "BKK", usual=1000)
WEEKEND = trip(50, "BUD", usual=120)


# --- priority ----------------------------------------------------------------------------------------


def test_priority_tunisia_mistake_world_weekend():
    w, e = (world(), [WORLD, MISTAKE]), (explore(), [WEEKEND])
    assert picked(e, w, TUN) == ("tunisia", 70)
    assert picked(e, w) == ("mistake", 60)
    assert picked(e, (world(), [WORLD])) == ("world", 500)
    assert picked(e) == ("weekend", 50)
    assert picked((explore(), []), (world(), [])) is None


def test_a_mistake_fare_counts_from_any_watch():
    assert picked((explore(), [trip(40, usual=120)]), (world(), [WORLD])) == ("mistake", 40)
    assert picked((tunisia(alert_below_eur=None), [trip(40, "NBE", usual=120)]), (world(), [WORLD])) == ("mistake", 40)


def test_best_score_wins_inside_a_class_not_the_lowest_price():
    better = trip(600, "BKK", out="2027-03-05", back="2027-03-13", usual=1400)
    assert picked((world(), [WORLD, better])) == ("world", 600)
    punished = replace(better, deal=replace(better.deal, score=0.3))
    assert picked((world(), [WORLD, punished])) == ("world", 500)


def test_exactly_one_message_whatever_there_is():
    p = choose([TUN, (world(), [WORLD, MISTAKE]), (explore(), [WEEKEND])], [], CFG)
    assert isinstance(p, Pick) and p.similar == []


# --- Tunisia -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("total", "vac", "ok"), [(80, 0, True), (80.01, 0, False), (70, 1, True), (70, 1.5, False), (60, 2, True), (50, 3, True), (51, 3, False)]
)
def test_tunisia_alert_below_includes_the_vacation_days(total, vac, ok):
    t = trip(total, "NBE", vac=vac)
    assert effective_price(t, CFG) == Decimal(str(total)) + 10 * Decimal(str(vac))
    assert (picked((tunisia(), [t])) is not None) is ok


def test_tunisia_needs_no_deal_label_and_may_have_its_own_limit():
    assert picked((tunisia(), [trip(79, "NBE", usual=80)])) == ("tunisia", 79)
    assert picked((tunisia(alert_below_eur=60), [trip(79, "NBE")])) is None
    assert picked((tunisia(alert_below_eur=None), [trip(20, "NBE")])) is None


def test_tunisia_prefers_the_lower_effective_price():
    long, short = trip(60, "NBE", vac=2.0), trip(75, "NBE", out="2027-03-05", back="2027-03-07", vac=0.0)
    assert picked((tunisia(), [long, short])) == ("tunisia", 75)


def test_tunisian_airports_are_left_to_the_tunisia_limit():
    t = trip(100, "NBE", usual=200)
    assert picked((tunisia(), [t]), (world(), [t]), (explore(), [t])) is None
    assert picked((tunisia(alert_below_eur=None), [t]), (world(), [t])) == ("world", 100)
    assert picked((tunisia(), []), (world(), [trip(90, "NBE", usual=300)])) == ("mistake", 90)


# --- what is worth a message -------------------------------------------------------------------------


def test_labels_savings_score_and_known_flights():
    assert worth_a_message(WORLD, CFG)
    assert not worth_a_message(trip(65, usual=100), CFG)  # 35 %
    assert not worth_a_message(trip(20, usual=44), CFG)  # saves 24 euros
    assert not worth_a_message(trip(50, usual=120, score=0.15), CFG)  # the penalties ate it
    assert not worth_a_message(replace(WORLD, kind="offer"), CFG)  # flights not known yet
    assert not worth_a_message(replace(WORLD, deal=None), CFG)
    assert worth_a_message(replace(WORLD, kind="bundle"), CFG)


# --- no repeats --------------------------------------------------------------------------------------


def sent(t: Trip, price: float | None = None, key: str | None = None) -> Sent:
    return Sent(key or t.key, t.out.dest, t.out_date, t.ret_date, Decimal(str(price)) if price is not None else t.total)


@pytest.mark.parametrize(("now", "repeat"), [(500, True), (491, True), (490.01, True), (490, False), (480, False), (520, True), (900, True)])
def test_same_trip_again_only_when_ten_euros_cheaper(now, repeat):
    t = trip(now, "BKK", usual=1000)
    assert is_repeat(t, [sent(t, 500)], CFG) is repeat


@pytest.mark.parametrize(("now", "repeat"), [(500, True), (510, True), (510.01, False), (491, True), (490, False)])
def test_similar_trips_count_as_the_same(now, repeat):
    other = trip(500, "BKK", out="2027-02-07", back="2027-02-12")
    assert is_repeat(trip(now, "BKK", out="2027-02-04", back="2027-02-07"), [sent(other)], CFG) is repeat


def test_other_places_and_dates_are_new():
    s = [sent(trip(500, "BKK", out="2027-02-05", back="2027-02-12"))]
    assert not is_repeat(trip(500, "JFK", out="2027-02-05", back="2027-02-12"), s, CFG)
    assert not is_repeat(trip(500, "BKK", out="2027-02-13", back="2027-02-20"), s, CFG)
    old = [Sent("something", None, None, None, Decimal(1))]  # rows from before this rework
    assert not is_repeat(trip(500, "BKK"), old, CFG)


def test_the_next_best_comes_after_the_reported_one():
    w = (world(), [WORLD, trip(450, "JFK", usual=800)])
    first = choose([w], [], CFG)
    assert first.trip.out.dest == "BKK"
    assert choose([w], [sent(first.trip)], CFG).trip.out.dest == "JFK"
    assert choose([w], [sent(t) for t in w[1]], CFG) is None


def test_a_reported_tunisia_deal_lets_the_others_through():
    assert picked(TUN, (world(), [WORLD]), sent=[sent(TUN[1][0])]) == ("world", 500)


# --- groups and text ---------------------------------------------------------------------------------


def test_similar_trips_go_into_one_message():
    a, b = trip(500, "BKK", usual=1000), trip(508, "BKK", out="2027-02-06", back="2027-02-13", usual=1000)
    c = trip(505, "BKK", out="2027-04-06", back="2027-04-13", usual=1000)
    p = choose([(world(), [c, b, a])], [], CFG)
    assert p.trip is a and p.similar == [b]


def test_message_text():
    t = trip(500, "BKK", out="2027-03-05", back="2027-03-13", usual=1034, vac=5.5)
    p = Pick("world", world(), t, [trip(508, "BKK", out="2027-03-06", back="2027-03-14")])
    fares = {x.id: {"booking_url": "https://www.kiwi.com/deep?from=BSL&to=BKK", "carrier": c} for x, c in ((t.out.first, "TK"), (t.ret.first, "EK"))}
    text = format_pick(p, fares, PLACES, "https://app.example")
    assert text.splitlines() == [
        "<b>World deal: Bangkok, Thailand</b>",
        "BSL → BKK",
        "Fri 5 Mar – Sat 13 Mar 2027, 8 nights, 5.5 vacation days",
        "Turkish + Emirates, direct",
        "<b>500 €</b>, usually ~1.030 € (−52 %)",
        "Also Sat 6 Mar – Sun 14 Mar 508 €",
        '<a href="https://www.kiwi.com/deep?from=BSL&amp;to=BKK">Open</a>',
    ]


def test_exactly_one_link_the_app_when_there_are_two_tickets():
    t = trip(50, usual=120)
    fares = {t.out.first.id: {"booking_url": "https://wizz"}, t.ret.first.id: {"booking_url": "https://easyjet"}}
    text = format_pick(Pick("weekend", explore(), t), fares, PLACES, "https://app.example")
    assert text.count("<a ") == 1 and "https://app.example/trip?watch=2&amp;key=BSL-BUD%3A2027-02-05%7C" in text
    assert "https://wizz" in format_pick(Pick("weekend", explore(), t), fares, PLACES, "")
    assert "<a " not in format_pick(Pick("weekend", explore(), t), {}, PLACES, "")


def test_tunisia_message_shows_what_it_counts_as():
    t = trip(70, "NBE", vac=1.0)
    text = format_pick(Pick("tunisia", tunisia(), t, [], Decimal(80)), {}, PLACES, "")
    assert "<b>Tunisia deal: Enfidha, Tunisia</b>" in text and "<b>70 €</b>, counts as 80 € with the vacation days" in text
    assert "1 vacation day" in text and "usually" not in text


def test_open_jaw_stops_separate_tickets_and_escaping():
    t = trip(60, usual=160)
    out = Journey((replace(t.out.first, stops=1, separate_tickets=True),))
    back = Journey((replace(t.ret.first, dest="FKB"),))
    places = {**PLACES, "BUD": PLACES["BUD"].model_copy(update={"city": "A & B"})}
    text = format_pick(Pick("mistake", explore(), replace(t, out=out, ret=back)), {}, places, "")
    assert "Possible mistake fare: A &amp; B" in text and "BSL → BUD, back BUD → FKB" in text
    assert "1 stop out, direct back" in text and "no protection" in text


def test_usually_is_rounded():
    assert [usually(Decimal(x)) for x in ("62.3", "299", "304", "1034.9")] == ["60 €", "300 €", "300 €", "1.030 €"]
