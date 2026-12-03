"""One message per run: priority, no repeats, groups, and what it says."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from urllib.parse import quote_plus

import httpx
import pytest
from conftest import AIRPORTS
from helpers import explore, leg, tunisia, world

from flight_tracker.alerts import Pick, Taste, choose, effective_price, is_repeat, worth_a_message
from flight_tracker.config import AppConfig
from flight_tracker.db import Sent
from flight_tracker.deals import Deal
from flight_tracker.models import AirportInfo
from flight_tracker.regions import region
from flight_tracker.telegram import Telegram, format_pick, pick_buttons, usually
from flight_tracker.trips import Journey, Trip
from flight_tracker.vacation import VacationCost

CFG = AppConfig()
PLACES = {
    **{
        k: a.model_copy(update={"country_code": c})
        for k, a in AIRPORTS.items()
        for c in [{"BKK": "TH", "NBE": "TN", "BUD": "HU", "JFK": "US"}.get(k, "ES")]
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
WEEKEND = trip(50, "MAD", usual=120)


# --- priority ----------------------------------------------------------------------------------------


def test_priority_tunisia_world_short():
    w, e = (world(), [WORLD, MISTAKE]), (explore(), [WEEKEND])
    assert picked(e, w, TUN) == ("tunisia", 70)
    assert picked(e, w) == ("world", 60)  # the mistake fare first, but inside World
    assert picked(e, (world(), [WORLD])) == ("world", 500)
    assert picked(e) == ("short", 50)
    assert picked((explore(), []), (world(), [])) is None


def test_a_mistake_fare_jumps_the_queue_only_inside_its_category():
    huge = trip(40, "MAD", usual=400)  # -90 %
    assert picked((explore(), [huge]), (world(), [WORLD])) == ("world", 500)
    assert picked((explore(), [huge]), TUN) == ("tunisia", 70)
    assert picked((world(), [WORLD, MISTAKE])) == ("world", 60)
    tun_mistake = trip(95, "NBE", usual=300)  # above "Alert below", but a mistake fare
    assert picked((tunisia(), [tun_mistake, trip(75, "TUN")])) == ("tunisia", 95)


def test_a_short_trip_costs_less_than_one_vacation_day():
    assert picked((explore(), [trip(50, "MAD", usual=120, vac=0.5)])) == ("short", 50)
    assert picked((explore(), [trip(50, "MAD", usual=120, vac=1.0)])) is None


def test_best_score_wins_inside_a_class_not_the_lowest_price():
    better = trip(600, "BKK", out="2027-03-05", back="2027-03-13", usual=1400)
    assert picked((world(), [WORLD, better])) == ("world", 600)
    punished = replace(better, deal=replace(better.deal, score=0.3))
    assert picked((world(), [WORLD, punished])) == ("world", 500)


def test_exactly_one_message_whatever_there_is():
    p = choose([TUN, (world(), [WORLD, MISTAKE]), (explore(), [WEEKEND])], [], CFG)
    assert isinstance(p, Pick) and p.similar == []


# --- visited places, regions, bridges ----------------------------------------------------------------


def place(iata: str, city: str, cc: str, metro_city: str = "") -> AirportInfo:
    return AirportInfo(iata=iata, city=city, country_code=cc, metro_city=metro_city, lat=0, lon=0, tz="UTC")


ATLAS = {
    a.iata: a
    for a in (
        place("BKK", "Bangkok", "TH"), place("JFK", "New York", "US"), place("NBE", "Enfidha", "TN"), place("MAD", "Madrid", "ES"),
        place("BUD", "Budapest", "HU"), place("OTP", "Bucharest", "RO"), place("BBU", "Bucharest", "RO"), place("BGY", "Bergamo", "IT", "Milan"),
        place("MXP", "Milan", "IT"), place("CMN", "Casablanca", "MA"),
    )
}  # fmt: skip


def taste(*visited: str) -> Taste:
    return Taste(ATLAS, frozenset(visited))


def test_metro_areas_are_one_place():
    assert ATLAS["OTP"].metro == ATLAS["BBU"].metro == "ro:bucharest"
    assert ATLAS["BGY"].metro == ATLAS["MXP"].metro == "it:milan"
    assert ATLAS["BUD"].metro == "hu:budapest" and ATLAS["BKK"].metro != ATLAS["BUD"].metro
    t = taste("ro:bucharest", "it:milan")
    assert t.seen("OTP") and t.seen("BBU") and t.seen("BGY") and t.seen("MXP")
    assert not t.seen("BUD") and not t.seen("XXX")  # unknown airports are new


def test_visited_places_never_make_a_message():
    def pick(*watches, visited=()):
        p = choose(watches, [], CFG, taste(*visited))
        return (p.kind, p.trip.out.dest) if p else None

    otp, bbu = trip(60, "OTP", usual=200), trip(55, "BBU", usual=200)
    assert pick((explore(), [otp, bbu])) == ("short", "BBU")
    assert pick((explore(), [otp, bbu]), visited=["ro:bucharest"]) is None
    assert pick((world(), [WORLD, trip(400, "JFK", usual=1000)]), visited=["th:bangkok"]) == ("world", "JFK")
    assert pick(TUN, visited=["tn:enfidha"]) == ("tunisia", "NBE")  # Tunisia is home, not a place to tick off


def test_regions_of_interest_get_a_boost():
    usa, thai = trip(520, "JFK", usual=1000), trip(580, "BKK", usual=1000)  # 48 % and 42 %
    assert region("TH") == "asia" and region("ma") == "africa" and region("US") == "" and region("RO") == "eastern_europe"
    assert region("MX") == "latin_america" and region("AE") == "middle_east" and region("ES") == ""
    p = choose([(world(), [usa, thai])], [], CFG, taste())
    assert p and p.trip.out.dest == "BKK"  # 42 + 10 beats 48
    flat = CFG.model_copy(update={"region_boost": {}})
    p = choose([(world(), [usa, thai])], [], flat, taste())
    assert p and p.trip.out.dest == "JFK"
    assert AppConfig.from_rows({"region_boost": {"asia": 30}}).region_boost["africa"] == 10  # one region changed, the others stay


def test_the_boost_is_only_for_world_not_for_short_trips():
    madrid, casablanca = trip(50, "MAD", usual=120), trip(70, "CMN", usual=140)  # 58 % and 50 %
    p = choose([(explore(), [madrid, casablanca])], [], CFG, taste())
    assert p and p.trip.out.dest == "MAD"


def test_a_bridge_gets_a_boost_inside_its_category():
    plain = trip(500, "BKK", usual=1000)
    bridge = replace(trip(540, "BKK", out="2027-05-05", back="2027-05-09", usual=1000), bridge="Ascension Day")
    assert picked((world(), [plain, bridge])) == ("world", 540)  # 46 + 10 beats 50
    weekend = trip(60, "MAD", usual=120)  # 50 %
    short_bridge = replace(trip(66, "MAD", out="2027-05-05", back="2027-05-09", usual=120, vac=0.5), bridge="Ascension Day")  # 45 %
    assert picked((explore(), [weekend, short_bridge])) == ("short", 66)
    tun = replace(trip(75, "NBE", out="2027-05-05", back="2027-05-09"), bridge="Ascension Day")
    assert picked((tunisia(), [trip(70, "NBE"), tun])) == ("tunisia", 75)  # 75 - 10 € beats 70


# --- Tunisia -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("total", "vac", "ok"), [(80, 0, True), (80.01, 0, False), (70, 1, True), (70, 1.5, False), (60, 2, True), (55, 2.5, True), (50, 3, False)]
)
def test_tunisia_alert_below_includes_the_vacation_days_and_needs_fewer_than_3(total, vac, ok):
    t = trip(total, "NBE", vac=vac)
    assert effective_price(t, CFG) == Decimal(str(total)) + 10 * Decimal(str(vac))
    assert (picked((tunisia(), [t])) is not None) is ok


def test_tunisia_needs_no_deal_label_and_may_have_its_own_limit():
    assert picked((tunisia(), [trip(79, "NBE", usual=80)])) == ("tunisia", 79)
    assert picked((tunisia(alert_below_eur=60), [trip(79, "NBE")])) is None
    assert picked((tunisia(alert_below_eur=None), [trip(20, "NBE")])) is None
    assert picked((tunisia(alert_below_eur=None), [trip(40, "NBE", usual=120)])) == ("tunisia", 40)  # a mistake fare still counts


def test_tunisia_prefers_the_lower_effective_price():
    long, short = trip(60, "NBE", vac=2.0), trip(75, "NBE", out="2027-03-05", back="2027-03-07", vac=0.0)
    assert picked((tunisia(), [long, short])) == ("tunisia", 75)


def test_tunisian_airports_are_left_to_the_tunisia_watch():
    t = trip(100, "NBE", usual=300)
    assert picked((tunisia(), [t]), (world(), [t]), (explore(), [t])) == ("tunisia", 100)  # as a mistake fare
    assert picked((tunisia(), []), (world(), [trip(90, "NBE", usual=300)]), (explore(), [trip(30, "NBE", usual=300)])) is None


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


def tunisia_fares(t: Trip) -> dict:
    return {
        t.out.first.id: {"booking_url": "https://tunisair/out", "carrier": "TU", "flight_no": "TU713", "via": []},
        t.ret.first.id: {"booking_url": "https://wizz/back", "carrier": "W6", "flight_no": "", "via": []},
    }


def test_message_text_separate_tickets():
    t = trip(122, "NBE", usual=185, vac=2.5)
    p = Pick("tunisia", tunisia(), t, [trip(125, "NBE", out=f"2027-02-{d:02d}", back=f"2027-02-{d + 2:02d}") for d in (6, 5, 7, 8)], Decimal(147))
    text = format_pick(p, tunisia_fares(t), PLACES)
    assert text.splitlines() == [
        "🇹🇳 <b>TUNISIA</b>, 34 % below usual",
        "Basel → Enfidha, 2 nights, 2.5 vacation days",
        "",
        "<b>OUTBOUND</b> Fri 5 Feb 2027",
        "BSL 18:30 → NBE 20:10, direct",
        "Tunisair TU713, <b>61 €</b>",
        "",
        "<b>RETURN</b> Sun 7 Feb 2027",
        "NBE 18:00 → BSL 19:40, direct",
        "Wizz Air, <b>61 €</b>",
        "",
        "Total <b>122 €</b>, usually ~185 €",
        "Other dates: Sat 6 Feb – Mon 8 Feb 125 €, Sun 7 Feb – Tue 9 Feb 125 €",  # two at most, the same dates are no other dates
    ]
    assert pick_buttons(p, tunisia_fares(t), "https://app.example") == [
        [("Book outbound", "https://tunisair/out"), ("Book return", "https://wizz/back")],
        [("Open in app", f"https://app.example/trip?watch=1&key={quote_plus(t.key)}")],
    ]


def test_message_text_single_ticket():
    t = trip(500, "BKK", out="2027-03-05", back="2027-03-13", usual=1034, vac=5.5, kind="bundle")
    out = replace(t.out.first, stops=1, arr_date=date(2027, 3, 6))
    t = replace(t, out=Journey((out,)))
    url = "https://www.kiwi.com/deep?from=BSL&to=BKK"
    fares = {
        out.id: {"booking_url": url, "carrier": "TK", "flight_no": "TK1924+TK68", "via": ["IST"], "arr_time": out.arr_time, "arr_estimated": True},
        t.ret.first.id: {"booking_url": url, "carrier": "EK", "flight_no": "EK1", "via": []},
    }
    p = Pick("world", world(), t)
    lines = format_pick(p, fares, PLACES).splitlines()
    assert lines[:2] == ["🇹🇭 <b>WORLD</b>, 52 % below usual", "Basel → Bangkok, 8 nights, 5.5 vacation days"]
    assert lines[4:6] == ["BSL 18:30 → BKK ~20:10 (+1), 1 stop via IST", "Turkish TK1924 + Turkish TK68, price in the total"]
    assert lines[-1] == "Total <b>500 €</b>, usually ~1.030 €"
    assert pick_buttons(p, fares, "https://app.example")[0] == [("Book trip", url)]


def test_unknown_times_and_airlines_keep_the_price():
    t = trip(70, "NBE", vac=1.0)
    bare = replace(t.out.first, dep_time=None, arr_time=None, arr_date=None, carrier="")
    dated = replace(t.ret.first, dep_time=None, arr_time=None, arr_date=None, carrier="TU")
    text = format_pick(Pick("tunisia", tunisia(), replace(t, out=Journey((bare,)), ret=Journey((dated,)))), {}, PLACES)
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
        "Total <b>70 €</b>",  # nothing stored to compare with
    ]
    timed = replace(t, out=Journey((replace(t.out.first, carrier=""),)))
    assert "BSL 18:30 → NBE 20:10, direct\ntime on booking page, <b>35 €</b>" in format_pick(Pick("tunisia", tunisia(), timed), {}, PLACES)
    no_arrival = replace(t, out=Journey((replace(t.out.first, arr_time=None),)))
    assert "BSL 18:30 → NBE, direct" in format_pick(Pick("tunisia", tunisia(), no_arrival), {}, PLACES)


def test_self_transfer_open_jaw_and_escaping():
    t = trip(60, usual=160)
    hub = Journey(
        (leg("BSL-STN", "2027-02-05", 10, "18:30", "19:10", carrier="FR"), leg("STN-BUD", "2027-02-06", 20, "07:00", "10:20", carrier="W6"))
    )
    back = Journey((replace(t.ret.first, dest="FKB"),))
    t = replace(t, out=hub, ret=back)
    places = {**PLACES, "BUD": PLACES["BUD"].model_copy(update={"city": "A & B"})}
    fares = {x.id: {"booking_url": f"https://x/{i}", "via": []} for i, x in enumerate((*hub.legs, *back.legs))}
    p = Pick("short", explore(), t, [trip(62, out="2027-02-06", back="2027-02-08")])
    text = format_pick(p, fares, places)
    assert "<b>MISTAKE FARE</b>, 62 % below usual" in text and "Basel → A &amp; B, " in text
    assert "BSL 18:30 → STN 19:10, Sat 6 Feb STN 07:00 → BUD 10:20, 1 stop via STN\nRyanair + Wizz Air, <b>30 €</b>" in text
    assert "BUD 18:00 → FKB 19:40" in text and text.endswith("\n⚠️ Self-transfer: separate tickets")
    assert len(text.splitlines()) == 14  # the longest there is
    assert pick_buttons(p, fares, "") == [[("Book outbound 1", "https://x/0"), ("Book outbound 2", "https://x/1"), ("Book return", "https://x/2")]]
    kiwi = replace(trip(60), out=Journey((replace(t.ret.first, separate_tickets=True),)))
    assert "⚠️" in format_pick(Pick("short", explore(), kiwi), {}, places)
    assert "⚠️" not in format_pick(Pick("short", explore(), trip(60)), {}, places)  # two tickets, but nothing to miss


def test_no_links_no_buttons():
    p = Pick("short", explore(), trip(50, usual=120))
    assert pick_buttons(p, {}, "") == []
    assert [[t for t, _ in row] for row in pick_buttons(p, {}, "https://app.example")] == [["Open in app"]]
    assert "below usual" not in format_pick(Pick("short", explore(), trip(130, usual=120)), {}, PLACES)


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
    t = replace(trip(90, "MAD", out="2027-05-05", back="2027-05-09", usual=200, vac=1.0), bridge="Ascension Day")
    lines = format_pick(Pick("world", world(), t), {}, PLACES).splitlines()
    assert lines[:2] == ["<b>WORLD</b>, 55 % below usual", "Basel → MAD, 4 nights, Bridge: Ascension Day + 1 vacation day"]
    two = replace(t, bridge="Good Friday & Easter Monday", vacation=VacationCost(2, True))
    assert "Bridge: Good Friday &amp; Easter Monday + 2 vacation days at most" in format_pick(Pick("short", explore(), two), {}, PLACES)
    assert len(format_pick(Pick("world", world(), t), {}, PLACES).splitlines()) <= 14


def test_usually_is_rounded():
    assert [usually(Decimal(x)) for x in ("62.3", "299", "304", "1034.9")] == ["60 €", "300 €", "300 €", "1.030 €"]
