"""Adapters against real saved responses (recorded 2026-11-30)."""

from __future__ import annotations

import json
from datetime import date, time
from decimal import Decimal

import httpx
import pytest
from conftest import AIRPORTS, FIXTURES

from flight_tracker.fx import Fx, parse_ecb
from flight_tracker.http import CircuitBreaker, PoliteClient, SourceBlocked, SourceError, Throttled
from flight_tracker.replay import ReplayTransport
from flight_tracker.sources.easyjet import EasyjetSource
from flight_tracker.sources.google_flights import (
    GoogleFlightsSource,
    hour_filter,
    parse_calendar,
    parse_page,
    suggested_dates,
)  # fmt: skip
from flight_tracker.sources.ryanair import RyanairSource
from flight_tracker.sources.wizz import WizzSource

G = FIXTURES / "google"


def make(cls, transport, **kw):
    return cls(PoliteClient(transport=transport, sleep=lambda _s: None), CircuitBreaker(), **kw)


def replay():
    return ReplayTransport(FIXTURES / "probe")


def serve(text: str, status: int = 200, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, text=text)

    return httpx.MockTransport(handler)


# --- Ryanair -----------------------------------------------------------------------------------------


def test_ryanair_cheapest_per_day():
    fares = make(RyanairSource, replay()).fetch_oneway("FKB", "STN", date(2027, 1, 1), date(2027, 1, 31))
    assert len(fares) == 21
    first = fares[0]
    assert (first.origin, first.dest, first.carrier, first.source) == ("FKB", "STN", "FR", "ryanair")
    assert first.dep_time and first.arr_time and first.arr_date
    assert min(f.price_eur for f in fares) == Decimal("16.99")
    assert first.bag_label == "personal item only"
    assert "originIata=FKB&destinationIata=STN" in first.booking_url
    assert len({f.dep_date for f in fares}) == len(fares)


def test_ryanair_cheapest_per_day_respects_the_date_window():
    fares = make(RyanairSource, replay()).fetch_oneway("FKB", "STN", date(2027, 1, 10), date(2027, 1, 31))
    assert fares and min(f.dep_date for f in fares) >= date(2027, 1, 10)


def test_ryanair_skips_unavailable_and_sold_out_days():
    src = make(RyanairSource, replay())
    price = {"value": 10.0, "currencyCode": "EUR"}
    rows = [
        {"day": "2027-02-02", "departureDate": None, "arrivalDate": None, "price": None, "soldOut": False, "unavailable": True},
        {"day": "2027-02-03", "departureDate": "2027-02-03T10:00:00", "arrivalDate": None, "price": price, "soldOut": True, "unavailable": False},
        {"day": "2027-02-04", "departureDate": "2027-02-04T10:00:00", "arrivalDate": None, "price": price, "soldOut": False, "unavailable": False},
    ]
    assert [f.dep_date for f in src.parse_cheapest_per_day("BSL", "ZAG", {"outbound": {"fares": rows}})] == [date(2027, 2, 4)]


def test_ryanair_evening_search_lists_all_destinations_after_the_threshold():
    fares = make(RyanairSource, replay()).fetch_day("FKB", date(2027, 1, 1), time(18, 15))
    assert len(fares) == 5
    assert all(f.dep_time >= time(18, 15) and f.origin == "FKB" and f.flight_no for f in fares)


def test_ryanair_returns():
    fares = make(RyanairSource, replay()).fetch_returns("FKB", date(2027, 1, 3))
    assert len(fares) == 19
    assert all(f.dest == "FKB" and f.dep_date == date(2027, 1, 3) for f in fares)


def test_ryanair_routes():
    found = make(RyanairSource, replay()).discover_routes("FKB")
    assert len(found.routes) == 33
    assert {"STN", "PMI"} <= {r.dest for r in found.routes}
    assert make(RyanairSource, replay()).discover_routes("SXB").routes == []  # 404: not served


# --- Wizz --------------------------------------------------------------------------------------------


def test_wizz_timetable_both_directions_in_eur_with_estimated_arrival():
    src = make(WizzSource, replay(), fx=Fx({"CHF": Decimal("0.93")}), airports=AIRPORTS)
    out, back = src.fetch_pair("BSL", "BUD", date(2027, 1, 1), date(2027, 1, 31))
    assert len(out) == len(back) == 31
    f = out[0]
    assert f.currency_orig == "CHF" and f.price_eur == (f.price_orig / Decimal("0.93")).quantize(Decimal("0.01"))
    assert f.arr_estimated and f.arr_time > f.dep_time
    assert back[0].origin == "BUD" and back[0].currency_orig == "CHF"  # priced in the outbound currency
    assert f.booking_url.endswith(f"/BSL/BUD/{f.dep_date}/null/1/0/0/null")


def test_wizz_ignores_sold_out_and_unpriced_days():
    src = make(WizzSource, replay())
    row = {"departureStation": "BSL", "arrivalStation": "BUD", "departureDate": "2027-01-01T10:00:00", "departureDates": []}
    assert src._parse([{**row, "priceType": "soldOut", "price": {"amount": 10, "currencyCode": "EUR"}}]) == []
    assert src._parse([{**row, "priceType": "checkPrice", "price": {"amount": 0, "currencyCode": "EUR"}}]) == []
    assert src._parse([{**row, "priceType": "price", "price": {"amount": 10, "currencyCode": "XXX"}}]) == []  # unknown currency


def test_wizz_routes_from_the_network_map():
    found = make(WizzSource, replay()).discover_routes("BSL")
    assert "BUD" in {r.dest for r in found.routes} and len(found.routes) == len(found.stations)
    assert make(WizzSource, replay()).discover_routes("SXB").routes == []


def test_wizz_bot_gate_is_reported_not_retried():
    seen: list = []
    src = make(WizzSource, serve("", 429, seen), api_version="29.27.0")
    with pytest.raises(SourceBlocked):
        src.fetch_pair("BSL", "BUD", date(2027, 1, 1), date(2027, 1, 31))
    assert sum("timetableV2" in str(r.url) for r in seen) == 1


def test_wizz_dates_beyond_the_schedule_are_empty_not_an_error():
    src = make(WizzSource, serve('{"validationCodes": ["InvalidTimeDateRange"]}', 400), api_version="29.27.0")
    assert src.fetch_pair("BSL", "BUD", date(2028, 1, 1), date(2028, 1, 31)) == ([], [])


# --- Google ------------------------------------------------------------------------------------------


def test_google_calendar_prices_only_operating_days():
    prices = parse_calendar((G / "calendar_BSL-NBE_2027-02.txt").read_text())
    assert prices == {
        date(2027, 2, d): Decimal(p) for d, p in ((3, 32), (7, 83), (10, 60), (14, 89), (17, 56), (21, 76), (24, 59), (28, 58))
    }  # fmt: skip
    assert len(parse_calendar((G / "calendar_SXB-TUN_2027-02-03.txt").read_text())) >= 10


def test_google_time_filtered_calendar_is_never_cheaper():
    whole = parse_calendar((G / "calendar_BSL-BCN_2027-02.txt").read_text())
    evening = parse_calendar((G / "calendar_BSL-BCN_2027-02_from18.txt").read_text())
    assert all(evening[d] >= whole[d] for d in evening)
    assert evening[date(2027, 2, 7)] == 56 and whole[date(2027, 2, 7)] == 40


def test_google_bare_error_is_a_rate_limit():
    with pytest.raises(Throttled, match="rate limit"):
        parse_calendar((G / "calendar_throttled_bare.txt").read_text())


def test_google_detailed_error_is_intermittent():
    with pytest.raises(SourceError, match="intermittent") as info:
        parse_calendar((G / "calendar_error_detail.txt").read_text())
    assert not isinstance(info.value, Throttled)


def test_google_calendar_request_and_fares():
    seen: list = []
    src = make(GoogleFlightsSource, serve((G / "calendar_BSL-BCN_2027-02_from18.txt").read_text(), seen=seen))
    fares = src.calendar("BSL", "BCN", date(2027, 2, 1), date(2027, 2, 28), dep_from_hour=18, carrier="VY")
    assert {f.slot for f in fares} == {"from18"} and {f.dep_not_before for f in fares} == {time(18)}
    assert fares[0].dep_time is None and fares[0].bag_label == "personal item only"
    assert "SOCS=" in seen[0].headers["cookie"]
    body = json.loads(json.loads(httpx.QueryParams(seen[0].content.decode())["f.req"])[1])
    segment = body[1][13][0]
    assert segment[:4] == [[[["BSL", 0]]], [[["BCN", 0]]], [18, 23, None, None], 1]
    with pytest.raises(ValueError, match="window too long"):
        src.calendar("BSL", "BCN", date(2027, 2, 1), date(2027, 4, 3))


@pytest.mark.parametrize(("name", "requests"), [("calendar_error_detail.txt", 2), ("calendar_throttled_bare.txt", 1)])
def test_google_calendar_retries_only_intermittent_errors_and_only_once(name, requests):
    seen: list = []
    src = make(GoogleFlightsSource, serve((G / name).read_text(), seen=seen))
    with pytest.raises(SourceError):
        src.calendar("BSL", "NBE", date(2027, 2, 1), date(2027, 2, 28))
    assert len(seen) == requests


def test_google_page_direct_flight_with_details():
    (i,) = parse_page((G / "page_BSL-NBE_2027-02-17.html").read_text())
    assert (i.carrier, i.flight_no, i.price, i.stops) == ("U2", "U21273", Decimal(56), 0)
    assert (i.dep_time, i.arr_time, i.dep_date) == (time(8, 35), time(10, 55), date(2027, 2, 17))
    both = parse_page((G / "page_SXB-TUN_2027-02-12.html").read_text())
    assert {(x.carrier, x.price) for x in both} == {("BJ", Decimal(90)), ("TU", Decimal(99))}


def test_google_page_full_hour_times_drop_the_minutes():
    vueling = next(i for i in parse_page((G / "page_BSL-BCN_2027-02-05.html").read_text()) if i.carrier == "VY")
    assert vueling.arr_time == time(21, 0)


def test_google_day_page_answers_every_departure_slot():
    src = make(GoogleFlightsSource, serve((G / "page_BSL-BCN_2027-02-05.html").read_text()))
    fares = {f.slot: f for f in src.day_page("BSL", "BCN", date(2027, 2, 5), hours=[18, 20])}
    assert (fares["day"].flight_no, fares["day"].price_eur) == ("VY1085", Decimal(41))
    assert fares["from18"].flight_no == "VY1085"
    assert (fares["from20"].flight_no, fares["from20"].price_eur) == ("U27104", Decimal(165))
    assert not fares["day"].only_flight


def test_google_connecting_itineraries():
    found = parse_page((G / "page_SXB-LIS_2027-02-05_connecting.html").read_text())
    assert found[0].stops == 1 and found[0].via == ["MAD"] and "+" in found[0].flight_no
    src = make(GoogleFlightsSource, serve((G / "page_SXB-LIS_2027-02-05_connecting.html").read_text()))
    (best,) = src.day_page("SXB", "LIS", date(2027, 2, 5), max_stops=2)
    assert (best.slot, best.stops, best.price_eur, best.arr_date) == ("c:day", 1, Decimal(152), date(2027, 2, 6))


def test_google_page_without_flights_yields_nearby_dates():
    html = (G / "page_BSL-NBE_2027-02-13_no_flight.html").read_text()
    assert parse_page(html) == []
    assert suggested_dates(html)[date(2027, 2, 14)] == 89
    fares = make(GoogleFlightsSource, serve(html)).day_page("BSL", "NBE", date(2027, 2, 13), hours=[18])
    assert date(2027, 2, 10) in {f.dep_date for f in fares} and {f.slot for f in fares} == {"day"}


def test_google_consent_wall_is_an_error_not_an_empty_day():
    src = make(GoogleFlightsSource, serve('<form action="https://consent.google.com/save">'))
    with pytest.raises(SourceError, match="consent"):
        src.day_page("BSL", "NBE", date(2027, 2, 13))


@pytest.mark.parametrize(("clock", "hour"), [(time(18, 0), 18), (time(18, 15), 19), (time(19, 30), 20), (time(14), 14)])
def test_google_hour_filter_rounds_up(clock, hour):
    assert hour_filter(clock) == hour


# --- easyJet, FX -------------------------------------------------------------------------------------


def test_easyjet_is_blocked_and_says_so():
    src = make(EasyjetSource, replay())
    (result,) = src.probe(date(2026, 11, 30))
    assert not result.ok and "403" in result.detail and "Google" in result.detail
    with pytest.raises(SourceBlocked):
        src.fetch_oneway("BSL", "NBE", date(2027, 2, 1), date(2027, 2, 2))


def test_fx():
    assert parse_ecb("<Cube currency='USD' rate='1.0900'/><Cube currency='CHF' rate='0.9300'/>") == {
        "USD": Decimal("1.0900"),
        "CHF": Decimal("0.9300"),
    }
    assert Fx({"CHF": Decimal("0.5")}).to_eur(Decimal(10), "CHF") == 20
    assert Fx().to_eur(Decimal(10), "EUR") == 10
    assert Fx().to_eur(Decimal(10), "ZZZ") is None
