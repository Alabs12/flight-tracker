"""Kiwi, Volotea and Tunisair against answers recorded on 2026-11-30 (ids and booking tokens removed)."""

from __future__ import annotations

import json
from datetime import date, time
from decimal import Decimal

import httpx
import pytest
from conftest import FIXTURES

from flight_tracker.config import AppConfig
from flight_tracker.fx import Fx
from flight_tracker.http import BROWSER_AGENT, USER_AGENT, CircuitBreaker, NotServed, PoliteClient, SourceBlocked, SourceError, Throttled
from flight_tracker.replay import ReplayTransport, answer_kiwi
from flight_tracker.sources import build_sources
from flight_tracker.sources.kiwi import KiwiSource, bag_text, parse, parse_returns, parse_sweep
from flight_tracker.sources.tunisair import TunisairSource, parse_price
from flight_tracker.sources.volotea import VoloteaSource

N = FIXTURES / "new_sources"


def load(name: str):
    return json.loads((N / name).read_text())


def make(cls, transport, **kw):
    return cls(PoliteClient(transport=transport, sleep=lambda _s: None), CircuitBreaker(), **kw)


def serve(payload, status=200, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(json.loads(request.content) if request.content else request)
        return httpx.Response(status, json=payload) if not isinstance(payload, str) else httpx.Response(status, text=payload)

    return httpx.MockTransport(handler)


# --- Kiwi --------------------------------------------------------------------------------------------


def test_kiwi_direct_flight():
    answer = parse(load("kiwi_BSL-NBE.json"))
    assert answer.complete and len(answer.fares) == 4
    f = answer.fares[0]
    assert (f.origin, f.dest, f.dep_date, f.dep_time) == ("BSL", "NBE", date(2027, 2, 3), time(8, 35))
    assert (f.arr_date, f.arr_time, f.carrier, f.flight_no) == (date(2027, 2, 3), time(10, 55), "U2", "U21273")
    assert (f.price_eur, f.stops, f.bag_label, f.separate_tickets) == (Decimal("47.00"), 0, "personal item only", False)
    assert f.booking_url == "https://www.kiwi.com/deep?from=BSL&to=NBE&departure=2027-02-03&lang=en"


def test_kiwi_anywhere_with_stops():
    fares = parse(load("kiwi_anywhere_BSL_after18.json")).fares
    assert len({f.dest for f in fares}) == len(fares) == 11
    assert all(f.dep_time >= time(18) for f in fares)
    tangier = next(f for f in fares if f.dest == "TNG")
    assert (tangier.stops, tangier.via, tangier.flight_no, tangier.slot) == (1, ["BCN"], "VY1085+VY8514", "VY1085+VY8514")
    assert tangier.arr_date == date(2027, 2, 6)
    assert tangier.separate_tickets is False  # both Vueling, no Kiwi guarantee involved


def test_kiwi_marks_combined_airlines():
    fares = parse(load("kiwi_back_to_BSL.json")).fares
    via_madrid = next(f for f in fares if f.flight_no == "W47402+U21016")
    assert via_madrid.separate_tickets and via_madrid.via == ["MAD"] and via_madrid.dest == "BSL"
    assert not any(f.separate_tickets for f in fares if f.stops == 0)


def test_kiwi_answer_of_fifty_counts_as_cut_off():
    answer = parse(load("kiwi_tunisia_feb.json"))
    assert len(answer.fares) == 50 and not answer.complete
    assert {("FRA", "MIR"), ("FRA", "TUN"), ("SXB", "TUN"), ("BSL", "NBE")} <= {(f.origin, f.dest) for f in answer.fares}


def test_kiwi_splits_a_cut_off_window():
    pool = load("kiwi_tunisia_feb.json")["data"]["onewayItineraries"]["itineraries"]
    asked = []

    def handler(request):
        body = json.loads(request.content)
        asked.append(body["variables"]["search"]["itinerary"]["outboundDepartureDate"])
        return httpx.Response(200, json=answer_kiwi(body, pool))

    src = make(KiwiSource, httpx.MockTransport(handler))
    answer = src.search_split(["BSL", "SXB", "FRA"], ["TUN", "NBE", "MIR"], date(2027, 2, 1), date(2027, 2, 28))
    assert [a["start"][:10] for a in asked] == ["2027-02-01", "2027-02-01", "2027-02-15"]
    assert answer.complete and len({(f.flight_no, f.dep_date) for f in answer.fares}) == 50


def test_kiwi_request_shape():
    seen = []
    src = make(KiwiSource, serve(load("kiwi_anywhere_BSL_after18.json"), seen=seen))
    src.search(["BSL"], None, date(2027, 2, 5), date(2027, 2, 5), not_before=time(18), max_stops=2, max_price=Decimal(80))
    v = seen[0]["variables"]
    assert "destination" not in v["search"]["itinerary"]
    assert v["search"]["itinerary"]["outboundDepartureDate"] == {"start": "2027-02-05T18:00:00", "end": "2027-02-05T23:59:59"}
    assert v["filter"]["maxStopsCount"] == 2 and v["filter"]["price"] == {"end": 80}


def test_kiwi_fetch_oneway_is_cheapest_per_day():
    src = make(KiwiSource, ReplayTransport(FIXTURES / "worker"))
    fares = src.fetch_oneway("SXB", "TUN", date(2027, 2, 1), date(2027, 2, 28))
    assert len({f.dep_date for f in fares}) == len(fares) == 8  # 16 flights of two airlines
    assert min(f.price_eur for f in fares) == 97


def test_kiwi_errors():
    with pytest.raises(SourceError, match="Introspection"):
        parse(load("kiwi_error.json"))
    with pytest.raises(SourceError, match="nope"):
        parse({"data": {"onewayItineraries": {"__typename": "AppError", "error": "nope"}}})
    ask = lambda src: src.search(["BSL"], ["NBE"], date(2027, 2, 1), date(2027, 2, 2))  # noqa: E731
    with pytest.raises(SourceBlocked):
        ask(make(KiwiSource, serve({}, 403)))
    with pytest.raises(Throttled):
        ask(make(KiwiSource, serve({}, 429)))
    with pytest.raises(SourceError, match="non-JSON"):
        ask(make(KiwiSource, serve("<html>")))


def test_kiwi_sweep_is_one_price_per_city_with_dates():
    far = parse_sweep(load("kiwi_sweep_far.json"), "t", 2)
    assert len(far.offers) == len({o.dest for o in far.offers}) > 60 and len(far.stations) == len(far.offers)
    assert all(o.ret_date > o.dep_date and o.nights == (o.ret_date - o.dep_date).days for o in far.offers)
    assert {o.origin for o in far.offers} <= {"BSL", "SXB", "FKB"} and min(o.price_eur for o in far.offers) > 400
    tokyo = next(s for s in far.stations if s.iata in ("NRT", "HND"))
    assert (tokyo.country_code, round(tokyo.lon)) == ("JP", 140)
    near = parse_sweep(load("kiwi_sweep_near.json"), "t", 1)
    assert len(near.offers) == 85 and all(1 <= o.nights <= 6 for o in near.offers)


def test_kiwi_return_ticket_is_two_halves_of_one_price():
    pairs = parse_returns(load("kiwi_returns_KUL.json"))
    out, back = pairs[0]
    assert out.price_eur + back.price_eur == 601 and abs(out.price_eur - back.price_eur) <= Decimal("0.01")
    assert out.bundle == back.bundle and out.slot == back.slot and len({p[0].bundle for p in pairs}) == len(pairs)
    assert (out.dest, back.origin, out.stops) == ("KUL", "KUL", len(out.via)) and out.duration_min > 600
    assert out.booking_url == back.booking_url and "&return=" in out.booking_url
    direct = parse_returns(load("kiwi_returns_ZAG.json"))[0][0]
    assert (direct.flight_no, direct.duration_min, direct.separate_tickets, direct.overnight_layover) == ("FR5870", 90, False, False)
    assert any(f.overnight_layover for p in pairs for f in p)


def test_kiwi_world_requests():
    seen = []
    src = make(KiwiSource, serve({"data": {"returnOnePerCityItineraries": {"__typename": "OnePerCityItineraries", "itineraries": []}}}, seen=seen))
    src.sweep("k", ["BSL", "FKB"], ["JFK", "BKK"], date(2027, 3, 1), date(2027, 3, 7), (7, 9), 2)
    src.sweep("k", ["BSL"], None, date(2027, 3, 4), date(2027, 3, 6), (2, 4), 1)
    a, b = (x["variables"]["search"]["itinerary"] for x in seen)
    assert a["destination"] == {"ids": ["Station:airport:JFK", "Station:airport:BKK"]} and a["nightsCount"] == {"start": 7, "end": 9}
    assert "destination" not in b and b["outboundDepartureDate"] == {"start": "2027-03-04T00:00:00", "end": "2027-03-06T23:59:59"}
    assert seen[0]["variables"]["filter"]["allowChangeInboundSource"] is False and seen[0]["variables"]["filter"]["maxStopsCount"] == 2
    with pytest.raises(SourceError, match="nope"):
        parse_sweep({"data": {"returnOnePerCityItineraries": {"__typename": "AppError", "error": "nope"}}}, "k", 1)


@pytest.mark.parametrize(
    ("info", "label"),
    [
        ({"includedCheckedBags": 1, "includedHandBags": 1, "includedPersonalItem": 1}, "checked bag included"),
        ({"includedCheckedBags": 0, "includedHandBags": 1, "includedPersonalItem": 1}, "cabin bag included"),
        ({"includedCheckedBags": 0, "includedHandBags": 0, "includedPersonalItem": 1}, "personal item only"),
        (None, "check bag rules"),
    ],
)
def test_kiwi_bags(info, label):
    assert bag_text(info) == label


# --- Volotea -----------------------------------------------------------------------------------------


def test_volotea_schedule_has_both_directions():
    out, back = make(VoloteaSource, ReplayTransport(FIXTURES / "worker")).fetch_pair("SXB", "TLS")
    assert len(out) == len(back) == 75
    f = min(out, key=lambda f: f.price_eur)
    assert f.price_eur == Decimal("24.00")  # public price incl. fee, not the lower Megavolotea one
    assert f.flight_no.startswith("V7") and f.dep_time and f.arr_time and (f.origin, f.dest) == ("SXB", "TLS")
    assert all((x.origin, x.dest) == ("TLS", "SXB") for x in back)


def test_volotea_skips_sold_out_and_connections():
    row = {
        "Departure": "202702051955", "Arrival": "202702052125", "FlightNumber": "2092", "AvailableSeats": 4, "ConnectionInformation": [],
        "Prices": [{"Price": 18.48, "PriceWithFee": 19.0, "FareType": "R", "Currency": "EUR"}],
    }  # fmt: skip
    src = make(VoloteaSource, serve({}))
    only_members = [{**row["Prices"][0], "FareType": "S"}]
    rows = [row, {**row, "AvailableSeats": 0}, {**row, "ConnectionInformation": ["x"]}, {**row, "Prices": only_members}, {**row, "Prices": []}]
    assert [f.price_eur for f in src.parse_schedule("SXB", "TLS", rows)] == [19]


def test_volotea_discovers_direct_markets_only():
    src = make(VoloteaSource, ReplayTransport(FIXTURES / "worker"))
    assert {r.dest for r in src.discover_routes("SXB").routes} == {"TLS", "BOD"}  # ZRH is a connection market
    assert src.discover_routes("BSL").routes == [] and src.http.requests == 1


def test_volotea_file_names_are_alphabetical():
    asked = []

    def handler(request):
        asked.append(request.url.path.rsplit("/", 1)[1])
        row = {
            "Departure": "202704171750", "Arrival": "202704172010", "FlightNumber": "1", "AvailableSeats": 4, "ConnectionInformation": [],
            "Prices": [{"Price": 30, "PriceWithFee": 31, "FareType": "R", "Currency": "EUR"}],
        }  # fmt: skip
        ok = asked[-1] == "AGP-SXB_schedule.json"
        return httpx.Response(200 if ok else 404, json={"AGP-SXB": [row, row], "SXB-AGP": [row]})

    out, back = make(VoloteaSource, httpx.MockTransport(handler)).fetch_pair("SXB", "AGP")
    assert asked == ["AGP-SXB_schedule.json"]
    assert (len(out), out[0].origin, len(back), back[0].origin) == (1, "SXB", 2, "AGP")


def test_volotea_404_means_not_served():
    with pytest.raises(NotServed):
        make(VoloteaSource, serve({}, 404)).fetch_pair("SXB", "AGP")
    with pytest.raises(SourceError):
        make(VoloteaSource, serve({}, 500)).fetch_pair("SXB", "AGP")


def test_volotea_rejects_a_foreign_file():
    with pytest.raises(SourceError):
        make(VoloteaSource, serve({"AAA-BBB": []})).fetch_pair("SXB", "TLS")


# --- Tunisair ----------------------------------------------------------------------------------------


def test_tunisair_month_calendar():
    src = make(TunisairSource, ReplayTransport(FIXTURES / "worker"), fx=Fx({"TND": Decimal("3.4")}))
    fares = src.fetch_oneway("TUN", "SXB", date(2027, 2, 1), date(2027, 2, 28))
    assert [f.dep_date.day for f in fares] == [1, 5, 8, 12, 15, 19, 22, 26]
    assert (fares[0].price_orig, fares[0].currency_orig, fares[0].price_eur) == (Decimal(211), "TND", Decimal("62.06"))
    assert fares[0].carrier == "TU" and fares[0].dep_time is None and fares[0].slot == "day"
    assert src.fetch_oneway("SXB", "TUN", date(2027, 2, 1), date(2027, 2, 28)) == []  # cached calendar without prices


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("211,000 TND", (Decimal(211), "TND")),
        ("1 211,500 TND", (Decimal("1211.5"), "TND")),
        ("1.211,500 TND", (Decimal("1211.5"), "TND")),
        ("93,50 EUR", (Decimal("93.5"), "EUR")),
        ("1.093 EUR", (Decimal(1093), "EUR")),
        ("€ 93", (Decimal(93), "EUR")),
        ("-", None),
        ("", None),
    ],
)
def test_tunisair_prices(text, expected):
    assert parse_price(text) == expected


# --- identity ----------------------------------------------------------------------------------------


def test_new_sources_and_ryanair_use_an_honest_name():
    sources = build_sources(AppConfig(), {}, Fx(), transport=serve({}))
    agent = {n: s.http.client.headers["User-Agent"] for n, s in sources.items()}
    assert {n for n, a in agent.items() if a == BROWSER_AGENT} == {"google", "wizz"}
    assert all("Mozilla" not in a for n, a in agent.items() if n not in ("google", "wizz")) and "Mozilla" not in USER_AGENT
