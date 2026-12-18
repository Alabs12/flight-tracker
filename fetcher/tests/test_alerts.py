"""One message per run, only for a deal by the price formula: the line, categories, mistake fares, no repeats, text."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from urllib.parse import quote_plus

import httpx
import pytest
from helpers import explore, leg, tunisia, world

from flight_tracker.alerts import Pick, Taste, choose, free_days, is_mistake, is_repeat, line
from flight_tracker.config import AppConfig
from flight_tracker.db import Sent
from flight_tracker.models import AirportInfo
from flight_tracker.regions import region
from flight_tracker.telegram import Telegram, format_pick, pick_buttons
from flight_tracker.trips import Journey, Trip
from flight_tracker.vacation import VacationCost

CFG = AppConfig()


def place(iata: str, city: str, cc: str, lat: float, lon: float, metro_city: str = "") -> AirportInfo:
    return AirportInfo(iata=iata, city=city, country_code=cc, metro_city=metro_city, lat=lat, lon=lon, tz="UTC")


ATLAS = {
    a.iata: a
    for a in (
        place("BSL", "Basel", "FR", 47.60, 7.52), place("SXB", "Strasbourg", "FR", 48.54, 7.63), place("FRA", "Frankfurt", "DE", 50.03, 8.56),
        place("NBE", "Enfidha", "TN", 36.08, 10.44), place("TUN", "Tunis", "TN", 36.85, 10.23),
        place("JED", "Jeddah", "SA", 21.68, 39.16), place("MED", "Medina", "SA", 24.55, 39.71),
        place("IST", "Istanbul", "TR", 41.26, 28.74), place("BKK", "Bangkok", "TH", 13.69, 100.75), place("CMN", "Casablanca", "MA", 33.37, -7.59),
        place("JFK", "New York", "US", 40.64, -73.78), place("LPA", "Gran Canaria", "ES", 27.93, -15.39),
        place("BCN", "Barcelona", "ES", 41.30, 2.08), place("MAD", "Madrid", "ES", 40.47, -3.56), place("PRG", "Prague", "CZ", 50.10, 14.26),
        place("BUD", "Budapest", "HU", 47.44, 19.26), place("OTP", "Bucharest", "RO", 44.57, 26.10), place("BBU", "Bucharest", "RO", 44.50, 26.10),
        place("BGY", "Bergamo", "IT", 45.67, 9.70, "Milan"), place("MXP", "Milan", "IT", 45.63, 8.72),
    )
}  # fmt: skip


def taste(*visited: str) -> Taste:
    return Taste(ATLAS, frozenset(visited))


def trip(
    total: float,
    dest="BCN",
    out="2027-02-05",
    back="2027-02-07",
    *,
    vac=0.0,
    kind="legs",
    low: float | None = None,
    dates=10,
    origin="BSL",
    limit=10000,
    **kw,
) -> Trip:
    """`low`: the cheapest stored price of the same place on other dates, known on `dates` dates."""
    half = Decimal(str(round(total / 2, 2)))
    a = leg(f"{origin}-{dest}", out, float(half), "18:30", "20:10", carrier="W6")
    b = leg(f"{dest}-{origin}", back, float(Decimal(str(total)) - half), "18:00", "19:40", carrier="U2")
    nights = (date.fromisoformat(back) - date.fromisoformat(out)).days
    other = Decimal(str(low)) if low is not None else None
    return Trip(
        Journey((a,)), Journey((b,)), VacationCost(vac, False), nights, "", Decimal(limit), kind=kind, other_low=other, other_dates=dates if other else 0, **kw
    )  # fmt: skip


def picked(*watches, sent=(), visited=()) -> tuple[str, str, Decimal] | None:
    p = choose(watches, list(sent), CFG, taste(*visited))
    return (p.kind, p.trip.out.dest, p.trip.total) if p else None


# --- the formula ------------------------------------------------------------------------------------------


def test_the_deal_price_goes_through_alas_examples():
    km = taste().km
    assert round(line(km("BSL", "JED"), CFG)) == 141  # Jeddah for 140 € was a deal
    assert round(line(km("BSL", "IST"), CFG)) == 75  # Istanbul for 70 €
    assert 35 <= line(km("BSL", "PRG"), CFG) <= line(km("BSL", "BCN"), CFG) <= 50  # Europe 30 to 50 €
    assert line(km("BSL", "BKK"), CFG) == pytest.approx(294, abs=1)  # Japan for 200 € would be far under it


@pytest.mark.parametrize(("dest", "days"), [("BCN", 1), ("PRG", 1), ("IST", 1.5), ("CMN", 2), ("LPA", 2.5), ("JED", 4), ("JFK", 6), ("BKK", 9)])
def test_far_trips_have_more_free_vacation_days(dest, days):
    assert free_days("unusual", taste().km("BSL", dest), trip(1, dest), CFG) == days


# --- categories, highest first -----------------------------------------------------------------------


def test_tunisia_then_jeddah_then_far_away_then_europe():
    tun, jed, far, eu = trip(95, "NBE"), trip(170, "JED", vac=5), trip(280, "BKK", vac=8), trip(40, "BCN")
    assert picked((tunisia(), [tun]), (world(), [jed, far]), (explore(), [eu])) == ("tunisia", "NBE", 95)
    assert picked((world(), [jed, far]), (explore(), [eu])) == ("priority", "JED", 170)
    assert picked((world(), [far]), (explore(), [eu])) == ("unusual", "BKK", 280)
    assert picked((explore(), [eu])) == ("europe", "BCN", 40)
    assert picked((explore(), []), (world(), [])) is None


def test_exactly_one_message_whatever_there_is():
    p = choose([(tunisia(), [trip(90, "NBE")]), (world(), [trip(150, "JED"), trip(60, "IST")]), (explore(), [trip(30)])], [], CFG, taste())
    assert isinstance(p, Pick) and p.kind == "tunisia" and p.similar == []


# --- Tunisia: 1.7 times the line (about 100 € to Enfidha), 3.5 free vacation days ----------------------


@pytest.mark.parametrize(("total", "vac", "ok"), [(99, 0, True), (102, 0, False), (99, 3.5, True), (90, 4, True), (95, 4, False), (50, 10, False)])
def test_tunisia_is_judged_by_the_formula_with_its_own_weight(total, vac, ok):
    assert (picked((tunisia(alert_below_eur=None), [trip(total, "NBE", vac=vac)])) is not None) is ok


def test_tunisia_from_far_airports_keeps_their_own_lower_limit_and_distances_count_from_basel():
    assert picked((tunisia(alert_below_eur=None), [trip(90, "TUN", origin="FRA", limit=80)])) is None
    assert picked((tunisia(alert_below_eur=None), [trip(79, "TUN", origin="FRA", limit=80)])) == ("tunisia", "TUN", 79)


def test_a_tunisia_watch_may_add_a_cap():
    assert picked((tunisia(alert_below_eur=70), [trip(75, "NBE")])) is None
    assert picked((tunisia(alert_below_eur=70), [trip(69, "NBE")])) == ("tunisia", "NBE", 69)


def test_fewer_vacation_days_win_through_the_formula():
    long, short = trip(70, "NBE", vac=5.0), trip(75, "NBE", out="2027-03-05", back="2027-03-07")
    assert picked((tunisia(alert_below_eur=None), [long, short])) == ("tunisia", "NBE", 75)  # 90 % of 78 € loses to 75 % of 100 €


def test_tunisian_airports_are_left_to_the_tunisia_watch():
    assert picked((tunisia(), []), (world(), [trip(40, "NBE", low=300)]), (explore(), [trip(30, "TUN")])) is None


# --- Jeddah and Medina: 1.3 times the line (about 180 €), 7 free vacation days -------------------------


@pytest.mark.parametrize(("total", "vac", "ok"), [(180, 7, True), (185, 0, False), (150, 8, True), (160, 8, False)])
def test_jeddah_and_medina(total, vac, ok):
    assert (picked((world(), [trip(total, "JED", vac=vac)])) is not None) is ok


def test_jeddah_counts_even_when_visited_and_from_frankfurt():
    assert picked((world(), [trip(140, "JED", origin="FRA")]), visited=["sa:jeddah"]) == ("priority", "JED", 140)


def test_the_message_names_the_city():
    p = choose([(world(), [trip(140, "JED", out="2027-03-05", back="2027-03-12", vac=4)])], [], CFG, taste())
    assert format_pick(p, {}, ATLAS).splitlines()[0] == "🇸🇦 <b>JEDDAH</b>"


# --- far away and Europe: the line itself ----------------------------------------------------------------


def test_far_away_follows_the_line():
    assert picked((world(), [trip(70, "IST")])) == ("unusual", "IST", 70)
    assert picked((world(), [trip(76, "IST")])) is None
    assert picked((world(), [trip(290, "BKK", vac=8)])) == ("unusual", "BKK", 290)
    assert picked((world(), [trip(300, "BKK", vac=8)])) is None
    assert picked((world(), [trip(245, "BKK", vac=10)])) == ("unusual", "BKK", 245)  # a day beyond the 9 free: 15 % less
    assert picked((world(), [trip(255, "BKK", vac=10)])) is None


def test_regions_and_distance_decide_the_order_not_the_price():
    assert region("TH") == "asia" and region("MA") == "africa" and region("TR") == "middle_east" and region("RO") == "eastern_europe"
    assert picked((world(), [trip(75, "CMN")])) == ("unusual", "CMN", 75)
    assert picked((world(), [trip(100, "LPA")])) == ("unusual", "LPA", 100)  # Spain, but 2,950 km away
    assert picked((world(), [trip(60, "BUD")])) is None  # the line is 46 €
    flat = CFG.model_copy(update={"unusual_regions": []})
    assert choose([(world(), [trip(75, "CMN")])], [], flat, taste()).kind == "europe"  # 2,030 km: same price, later in line


@pytest.mark.parametrize(("total", "vac", "ok"), [(36, 1, True), (38, 0, False), (30, 1.5, True), (30, 3, False)])
def test_europe_follows_the_line_with_one_free_vacation_day(total, vac, ok):
    assert (picked((explore(), [trip(total, "PRG", vac=vac)])) is not None) is ok


def test_a_bridge_over_a_holiday_has_one_free_day_more_and_ranks_better():
    plain = trip(50, "MAD", vac=2.0)
    bridge = replace(trip(50, "MAD", out="2027-05-05", back="2027-05-09", vac=2.0), bridge="Ascension Day")
    assert picked((explore(), [plain])) is None  # 2 days: 15 % under 56 €
    assert picked((explore(), [bridge])) == ("europe", "MAD", 50)
    a, b = trip(30, "PRG"), replace(trip(48, "MAD", out="2027-05-05", back="2027-05-09"), bridge="Ascension Day")
    assert picked((explore(), [a, b])) == ("europe", "MAD", 48)  # 86 % - 10 beats 81 %
    assert "Bridge: Ascension Day + 2 vacation days" in format_pick(Pick("europe", explore(), bridge), {}, ATLAS)


def test_the_lowest_share_of_its_deal_price_wins_inside_a_category():
    assert picked((world(), [trip(280, "BKK", vac=8), trip(60, "IST")])) == ("unusual", "IST", 60)  # 80 % beats 95 %
    assert picked((world(), [trip(250, "BKK"), trip(67, "IST")])) == ("unusual", "BKK", 250)  # 85 % beats 90 %


# --- visited places -------------------------------------------------------------------------------------


def test_metro_areas_are_one_place():
    assert ATLAS["OTP"].metro == ATLAS["BBU"].metro == "ro:bucharest"
    assert ATLAS["BGY"].metro == ATLAS["MXP"].metro == "it:milan"
    t = taste("ro:bucharest", "it:milan")
    assert t.seen("OTP") and t.seen("BBU") and t.seen("BGY") and t.seen("MXP")
    assert not t.seen("BUD") and not t.seen("XXX")  # unknown airports are new


def test_visited_places_never_make_a_message_except_tunisia_and_priority_places():
    assert picked((explore(), [trip(40, "OTP"), trip(45, "BBU")])) == ("europe", "OTP", 40)
    assert picked((explore(), [trip(40, "OTP"), trip(45, "BBU")]), visited=["ro:bucharest"]) is None
    assert picked((world(), [trip(280, "BKK"), trip(70, "IST")]), visited=["th:bangkok"]) == ("unusual", "IST", 70)
    assert picked((tunisia(), [trip(70, "NBE")]), visited=["tn:enfidha"]) == ("tunisia", "NBE", 70)


# --- mistake fares --------------------------------------------------------------------------------------


def test_a_mistake_fare_is_half_the_cheapest_other_date_with_enough_dates_known():
    assert is_mistake(trip(150, low=300), CFG) and not is_mistake(trip(151, low=300), CFG)
    assert not is_mistake(trip(100, low=300, dates=7), CFG)  # too few other dates to tell
    assert not is_mistake(trip(100), CFG)


def test_a_mistake_fare_passes_the_line_but_not_too_many_vacation_days():
    assert picked((explore(), [trip(150, "PRG", low=300)])) == ("europe", "PRG", 150)
    assert picked((explore(), [trip(150, "PRG", low=300, vac=8)])) is None  # 7 days beyond the free one: no price is a deal
    assert picked((world(), [trip(500, "JFK", vac=6, low=1100)])) == ("unusual", "JFK", 500)


def test_a_mistake_fare_goes_first_but_only_inside_its_category():
    cheap, mistake = trip(30, "PRG"), trip(48, "MAD", out="2027-03-05", back="2027-03-07", low=200)
    assert picked((explore(), [cheap, mistake])) == ("europe", "MAD", 48)
    assert picked((tunisia(), [trip(95, "NBE")]), (world(), [trip(500, "JFK", low=1100)])) == ("tunisia", "NBE", 95)


def test_the_mistake_fare_message_says_how_far_below_every_other_date():
    p = choose([(world(), [trip(500, "JFK", vac=6, low=1100)])], [], CFG, taste())
    text = format_pick(p, {}, ATLAS).splitlines()
    assert text[0] == "🇺🇸 <b>MISTAKE FARE</b>, 55 % below every other date"
    assert text[-1] == "Total <b>500 €</b>, other weeks from 1.100 €"


def test_flights_must_be_known():
    assert picked((world(), [trip(100, "JED", kind="offer")])) is None
    assert picked((world(), [trip(100, "JED", kind="bundle")])) == ("priority", "JED", 100)


# --- no repeats --------------------------------------------------------------------------------------


def sent(t: Trip, price: float | None = None, key: str | None = None) -> Sent:
    return Sent(key or t.key, t.out.dest, t.out_date, t.ret_date, Decimal(str(price)) if price is not None else t.total)


@pytest.mark.parametrize(("now", "repeat"), [(150, True), (141, True), (140.01, True), (140, False), (130, False), (170, True)])
def test_same_trip_again_only_when_ten_euros_cheaper(now, repeat):
    t = trip(now, "JED")
    assert is_repeat(t, [sent(t, 150)], CFG) is repeat


@pytest.mark.parametrize(("now", "repeat"), [(150, True), (160, True), (160.01, False), (141, True), (140, False)])
def test_similar_trips_count_as_the_same(now, repeat):
    other = trip(150, "JED", out="2027-02-07", back="2027-02-12")
    assert is_repeat(trip(now, "JED", out="2027-02-04", back="2027-02-07"), [sent(other)], CFG) is repeat


def test_other_places_and_dates_are_new():
    s = [sent(trip(150, "JED", out="2027-02-05", back="2027-02-12"))]
    assert not is_repeat(trip(150, "MED", out="2027-02-05", back="2027-02-12"), s, CFG)
    assert not is_repeat(trip(150, "JED", out="2027-02-13", back="2027-02-20"), s, CFG)
    old = [Sent("something", None, None, None, Decimal(1))]  # rows from before the World rework
    assert not is_repeat(trip(150, "JED"), old, CFG)


def test_the_next_best_comes_after_the_reported_one():
    w = (world(), [trip(120, "JED"), trip(150, "MED")])
    first = choose([w], [], CFG, taste())
    assert first.trip.out.dest == "JED"
    assert choose([w], [sent(first.trip)], CFG, taste()).trip.out.dest == "MED"
    assert choose([w], [sent(t) for t in w[1]], CFG, taste()) is None


def test_a_reported_tunisia_deal_lets_the_others_through():
    tun = trip(90, "NBE")
    assert picked((tunisia(), [tun]), (world(), [trip(150, "JED")]), sent=[sent(tun)]) == ("priority", "JED", 150)


# --- groups and text ---------------------------------------------------------------------------------


def test_similar_trips_go_into_one_message():
    a, b = trip(140, "JED"), trip(148, "JED", out="2027-02-06", back="2027-02-13")
    c = trip(145, "JED", out="2027-04-06", back="2027-04-13")
    p = choose([(world(), [c, b, a])], [], CFG, taste())
    assert p.trip is a and p.similar == [b]


def tunisia_fares(t: Trip) -> dict:
    return {
        t.out.first.id: {"booking_url": "https://tunisair/out", "carrier": "TU", "flight_no": "TU713", "via": []},
        t.ret.first.id: {"booking_url": "https://wizz/back", "carrier": "W6", "flight_no": "", "via": []},
    }


def test_message_text_separate_tickets():
    t = trip(92, "NBE", vac=2.5, low=118)
    p = Pick("tunisia", tunisia(), t, [trip(95, "NBE", out=f"2027-02-{d:02d}", back=f"2027-02-{d + 2:02d}") for d in (6, 5, 7, 8)], Decimal(100))
    text = format_pick(p, tunisia_fares(t), ATLAS)
    assert text.splitlines() == [
        "🇹🇳 <b>TUNISIA</b>",
        "Basel → Enfidha, 2 nights, 2.5 vacation days",
        "",
        "<b>OUTBOUND</b> Fri 5 Feb 2027",
        "BSL 18:30 → NBE 20:10, direct",
        "Tunisair TU713, <b>46 €</b>",
        "",
        "<b>RETURN</b> Sun 7 Feb 2027",
        "NBE 18:00 → BSL 19:40, direct",
        "Wizz Air, <b>46 €</b>",
        "",
        "Total <b>92 €</b>, other weeks from 118 €",
        "Other dates: Sat 6 Feb – Mon 8 Feb 95 €, Sun 7 Feb – Tue 9 Feb 95 €",  # two at most, the same dates are no other dates
    ]
    assert pick_buttons(p, tunisia_fares(t), "https://app.example") == [
        [("Book outbound", "https://tunisair/out"), ("Book return", "https://wizz/back")],
        [("Open in app", f"https://app.example/trip?watch=1&key={quote_plus(t.key)}")],
    ]


def test_message_text_single_ticket():
    t = trip(330, "BKK", out="2027-03-05", back="2027-03-13", vac=5.5, kind="bundle")
    out = replace(t.out.first, stops=1, arr_date=date(2027, 3, 6))
    t = replace(t, out=Journey((out,)))
    url = "https://www.kiwi.com/deep?from=BSL&to=BKK"
    fares = {
        out.id: {"booking_url": url, "carrier": "TK", "flight_no": "TK1924+TK68", "via": ["IST"], "arr_time": out.arr_time, "arr_estimated": True},
        t.ret.first.id: {"booking_url": url, "carrier": "EK", "flight_no": "EK1", "via": []},
    }
    p = Pick("unusual", world(), t)
    lines = format_pick(p, fares, ATLAS).splitlines()
    assert lines[:2] == ["🇹🇭 <b>FAR AWAY</b>", "Basel → Bangkok, 8 nights, 5.5 vacation days"]
    assert lines[4:6] == ["BSL 18:30 → BKK ~20:10 (+1), 1 stop via IST", "Turkish TK1924 + Turkish TK68, price in the total"]
    assert lines[-1] == "Total <b>330 €</b>"  # nothing stored to compare with
    assert pick_buttons(p, fares, "https://app.example")[0] == [("Book trip", url)]


def test_unknown_times_and_airlines_keep_the_price():
    t = trip(70, "NBE", vac=1.0)
    bare = replace(t.out.first, dep_time=None, arr_time=None, arr_date=None, carrier="")
    dated = replace(t.ret.first, dep_time=None, arr_time=None, arr_date=None, carrier="TU")
    text = format_pick(Pick("tunisia", tunisia(), replace(t, out=Journey((bare,)), ret=Journey((dated,)))), {}, ATLAS)
    assert text.splitlines() == [
        "🇹🇳 <b>TUNISIA</b>",
        "Basel → Enfidha, 2 nights, 1 vacation day",
        "",
        "<b>OUTBOUND</b> Fri 5 Feb 2027",
        "BSL → NBE, time on booking page, direct",
        "<b>35 €</b>",
        "",
        "<b>RETURN</b> Sun 7 Feb 2027",
        "NBE → BSL, time on booking page, direct",
        "Tunisair, <b>35 €</b>",
        "",
        "Total <b>70 €</b>",
    ]
    timed = replace(t, out=Journey((replace(t.out.first, carrier=""),)))
    assert "BSL 18:30 → NBE 20:10, direct\ntime on booking page, <b>35 €</b>" in format_pick(Pick("tunisia", tunisia(), timed), {}, ATLAS)
    no_arrival = replace(t, out=Journey((replace(t.out.first, arr_time=None),)))
    assert "BSL 18:30 → NBE, direct" in format_pick(Pick("tunisia", tunisia(), no_arrival), {}, ATLAS)


def test_self_transfer_open_jaw_and_escaping():
    t = trip(48, "BUD", low=200)
    hub = Journey(
        (leg("BSL-STN", "2027-02-05", 10, "18:30", "19:10", carrier="FR"), leg("STN-BUD", "2027-02-06", 14, "07:00", "10:20", carrier="W6"))
    )
    back = Journey((replace(t.ret.first, dest="FKB"),))
    t = replace(t, out=hub, ret=back)
    places = {**ATLAS, "BUD": ATLAS["BUD"].model_copy(update={"city": "A & B"})}
    fares = {x.id: {"booking_url": f"https://x/{i}", "via": []} for i, x in enumerate((*hub.legs, *back.legs))}
    p = Pick("europe", explore(), t, [trip(50, "BUD", out="2027-02-06", back="2027-02-08")], mistake=True)
    text = format_pick(p, fares, places)
    assert "<b>MISTAKE FARE</b>, 76 % below every other date" in text and "Basel → A &amp; B, " in text
    assert "BSL 18:30 → STN 19:10, Sat 6 Feb STN 07:00 → BUD 10:20, 1 stop via STN\nRyanair + Wizz Air, <b>24 €</b>" in text
    assert "BUD 18:00 → FKB 19:40" in text and text.endswith("\n⚠️ Self-transfer: separate tickets")
    assert len(text.splitlines()) == 14  # the longest there is
    assert pick_buttons(p, fares, "") == [[("Book outbound 1", "https://x/0"), ("Book outbound 2", "https://x/1"), ("Book return", "https://x/2")]]
    kiwi = replace(trip(40), out=Journey((replace(t.ret.first, separate_tickets=True),)))
    assert "⚠️" in format_pick(Pick("europe", explore(), kiwi), {}, places)
    assert "⚠️" not in format_pick(Pick("europe", explore(), trip(40)), {}, places)  # two tickets, but nothing to miss


def test_no_links_no_buttons():
    p = Pick("europe", explore(), trip(40))
    assert pick_buttons(p, {}, "") == []
    assert [[t for t, _ in row] for row in pick_buttons(p, {}, "https://app.example")] == [["Open in app"]]
    assert "usually" not in format_pick(p, {}, ATLAS)


def test_buttons_are_sent_as_an_inline_keyboard_and_a_refused_link_does_not_keep_the_message_back():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        bad = "reply_markup" in seen[-1] and "bad" in json.dumps(seen[-1])
        return httpx.Response(400, json={"description": "Bad Request: BUTTON_URL_INVALID"}) if bad else httpx.Response(200, json={"ok": True})

    telegram = Telegram("T", transport=httpx.MockTransport(handler), sleep=lambda _s: None)
    telegram.send("1", "x", [[("A", "https://a"), ("B", "https://b")], [("C", "https://c")]])
    assert seen[0]["parse_mode"] == "HTML" and seen[0]["reply_markup"] == {
        "inline_keyboard": [[{"text": "A", "url": "https://a"}, {"text": "B", "url": "https://b"}], [{"text": "C", "url": "https://c"}]]
    }
    telegram.send("1", "y", [[("A", "https://bad")]])
    assert len(seen) == 3 and "reply_markup" not in seen[2]
    telegram.send("1", "z")
    assert "reply_markup" not in seen[3]


def test_a_bridge_says_so():
    t = replace(trip(45, "MAD", out="2027-05-05", back="2027-05-09", vac=1.0), bridge="Ascension Day")
    lines = format_pick(Pick("europe", explore(), t), {}, ATLAS).splitlines()
    assert lines[:2] == ["🇪🇸 <b>EUROPE</b>", "Basel → Madrid, 4 nights, Bridge: Ascension Day + 1 vacation day"]
    two = replace(t, bridge="Good Friday & Easter Monday", vacation=VacationCost(2, True))
    assert "Bridge: Good Friday &amp; Easter Monday + 2 vacation days at most" in format_pick(Pick("europe", explore(), two), {}, ATLAS)
