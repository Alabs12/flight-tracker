"""Whole pipeline against a real Postgres, no network."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

import httpx
import pytest
from conftest import FIXTURES, NOW
from helpers import fare

from flight_tracker import cleanup, db
from flight_tracker.config import Env
from flight_tracker.deals import Prior, Sample
from flight_tracker.http import SourceBlocked, SourceError
from flight_tracker.replay import ReplayTransport
from flight_tracker.runner import Runner
from flight_tracker.sources.google_flights import GoogleFlightsSource, parse_calendar, parse_page, suggested_dates
from flight_tracker.sources.ryanair import RyanairSource
from flight_tracker.telegram import Telegram

pytestmark = pytest.mark.db
ENV = Env(database_url="", telegram_bot_token="T", telegram_chat_id="42", web_url="https://app.example", trigger="test")


class FakeTelegram(Telegram):
    def __init__(self, fail: bool = False) -> None:
        self.messages: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if fail:
                return httpx.Response(400, json={"description": "chat not found"})
            self.messages.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True})

        super().__init__("T", transport=httpx.MockTransport(handler), sleep=lambda _s: None)


def runner(conn, *, now=NOW, telegram=None, transport=None, env=ENV, **kw) -> Runner:
    return Runner(
        conn, env, now=now, telegram=telegram or FakeTelegram(), transport=transport or ReplayTransport(FIXTURES / "live"), sleep=lambda _s: None, **kw
    )  # fmt: skip


def one(conn, sql, *args):
    row = conn.execute(sql, args).fetchone()
    return next(iter(row.values()))


def test_migrations_are_idempotent_and_seed_defaults(conn):
    assert not [x for x in db.migrate(conn) if not x.startswith("seed/")]
    assert one(conn, "SELECT array_agg(mode ORDER BY id) FROM watches") == ["tunisia", "explore", "world", "world"]
    assert one(conn, "SELECT alert_below_eur FROM watches WHERE mode = 'tunisia'") is None  # no cap: the formula decides
    assert one(conn, "SELECT far_origins FROM watches WHERE mode = 'world' AND dests IS NULL") == ["FRA"]  # beyond Europe also from Frankfurt
    jeddah = conn.execute("SELECT origins, dests, bands FROM watches WHERE dests @> '{JED}'").fetchone()
    assert jeddah["origins"] == ["BSL", "SXB", "FKB", "FRA"] and jeddah["dests"] == ["JED", "MED"] and jeddah["bands"][0]["vac_max"] == 7
    assert one(conn, "SELECT max_price_by_origin->>'FRA' FROM watches WHERE mode = 'tunisia'") == "80"
    assert str(one(conn, "SELECT after_work_dep FROM origin_settings WHERE iata = 'FKB'")) == "18:15:00"
    conn.execute("DELETE FROM watches")
    conn.execute("UPDATE origin_settings SET after_work_dep = '17:00' WHERE iata = 'FKB'")
    db.migrate(conn)
    assert one(conn, "SELECT count(*) FROM watches") == 0  # deleted watches stay deleted
    assert str(one(conn, "SELECT after_work_dep FROM origin_settings WHERE iata = 'FKB'")) == "17:00:00"


def test_history_is_written_only_on_change(conn):
    f = fare("BSL-NBE", "2027-02-03", 32)
    assert db.upsert_fares(conn, [f], NOW) == (1, 1)
    assert db.upsert_fares(conn, [f], NOW + timedelta(hours=6)) == (1, 0)
    assert db.upsert_fares(conn, [fare("BSL-NBE", "2027-02-03", 30)], NOW + timedelta(hours=12)) == (1, 1)
    assert [r["price_eur"] for r in conn.execute("SELECT price_eur FROM fare_history ORDER BY seen_at")] == [32, 30]
    row = conn.execute("SELECT first_seen, last_seen FROM fares").fetchone()
    assert row["first_seen"] == NOW and row["last_seen"] == NOW + timedelta(hours=12)


def test_duplicate_fares_in_one_batch_keep_the_cheapest(conn):
    assert db.upsert_fares(conn, [fare("BSL-NBE", "2027-02-03", 40), fare("BSL-NBE", "2027-02-03", 32)], NOW) == (1, 1)
    assert one(conn, "SELECT price_eur FROM fares") == 32


def page_fare(price, only):
    return fare("BSL-NBE", "2027-02-03", price, "@0835", "google", carrier="U2", flight_no="U21273", only_flight=only).model_copy(
        update={"slot": "day"}
    )


def test_details_survive_only_while_they_are_certain(conn):
    def calendar(price):
        db.upsert_fares(conn, [fare("BSL-NBE", "2027-02-03", price, "day", "google")], NOW + timedelta(hours=price))
        return conn.execute("SELECT dep_time, flight_no FROM fares").fetchone()

    db.upsert_fares(conn, [page_fare(50, only=False)], NOW)
    assert calendar(50)["flight_no"] == "U21273"  # same price: still that flight
    assert calendar(45) == {"dep_time": None, "flight_no": ""}  # other price, several flights that day: unknown
    db.upsert_fares(conn, [page_fare(50, only=True)], NOW)
    assert calendar(44)["flight_no"] == "U21273"  # the only flight: details stay


def test_ryanair_flight_number_survives_the_calendar_answer(conn):
    db.upsert_fares(conn, [fare("FKB-STN", "2027-02-05", 30, flight_no="FR8095", carrier="FR")], NOW)
    db.upsert_fares(conn, [fare("FKB-STN", "2027-02-05", 25, carrier="FR")], NOW)
    assert one(conn, "SELECT flight_no FROM fares") == "FR8095"


def test_retire_missing(conn):
    db.upsert_fares(conn, [fare("BSL-NBE", "2027-02-03", 30), fare("BSL-NBE", "2027-02-04", 30), fare("BSL-NBE", "2027-02-05", 30, "@1500"),
                           fare("BSL-NBE", "2027-03-03", 30)], NOW)  # fmt: skip
    answer = [fare("BSL-NBE", "2027-02-03", 30), fare("BSL-NBE", "2027-02-05", 40)]
    db.retire_missing(conn, "ryanair", "BSL", "NBE", date(2027, 2, 1), date(2027, 2, 28), answer)
    active = {str(r["dep_date"]) for r in conn.execute("SELECT dep_date FROM fares WHERE active")}
    assert active == {"2027-02-03", "2027-03-03"}  # 04: gone, 05: cheaper than the new cheapest, March: not asked


def test_retire_day_and_slot(conn):
    db.upsert_fares(
        conn,
        [fare("FKB-STN", "2027-02-05", 30, "@1900"), fare("FKB-STN", "2027-02-05", 10, "@0600"), fare("FKB-PMI", "2027-02-05", 30, "@1900")],
        NOW,
    )
    db.retire_day(conn, "ryanair", "FKB", date(2027, 2, 5), "18:15", [fare("FKB-STN", "2027-02-05", 30, "@1900")])
    assert {(r["dest"], r["slot"]) for r in conn.execute("SELECT dest, slot FROM fares WHERE active")} == {("STN", "@1900"), ("STN", "@0600")}
    db.upsert_fares(conn, [fare("BSL-LIS", "2027-02-05", 30, "from18", "google"), fare("BSL-LIS", "2027-02-05", 20, "day", "google")], NOW)
    db.retire_missing(conn, "google", "BSL", "LIS", date(2027, 2, 1), date(2027, 2, 28), [], "from18")
    assert [r["slot"] for r in conn.execute("SELECT slot FROM fares WHERE active AND source = 'google'")] == ["day"]


def test_stale_fares_are_not_offered(conn):
    cfg = db.load_config(conn)
    near, far = (NOW.date() + timedelta(days=d) for d in (10, 300))
    db.upsert_fares(conn, [fare("BSL-NBE", str(near), 30), fare("BSL-NBE", str(far), 30)], NOW)
    ids = lambda days: {x.dep_date for x in db.load_legs(conn, cfg, NOW + timedelta(days=days))}  # noqa: E731
    assert ids(2) == {near, far}
    assert ids(4) == {far}  # next 60 days: three days are too old
    assert ids(15) == set()


def test_run_over_recorded_responses_builds_real_trips(conn):
    """Replays the live recording of 2026-11-30 (unrecorded requests get empty answers)."""
    conn.execute("""INSERT INTO app_settings (key, value) VALUES ('max_requests', '{"ryanair": 900, "wizz": 700}'), ('disabled_sources', '["google"]')
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
    transport, telegram = ReplayTransport(FIXTURES / "live"), FakeTelegram()
    result = runner(conn, transport=transport, telegram=telegram).run()
    assert transport.hits >= 120
    assert result.stats["ryanair"].status == "ok" and result.stats["wizz"].status == "ok"
    assert one(conn, "SELECT count(*) FROM fares") > 300
    assert one(conn, "SELECT count(*) FROM fares") == one(conn, "SELECT count(*) FROM fare_history")
    best = conn.execute("SELECT * FROM trip_cache ORDER BY total_eur LIMIT 1").fetchone()
    assert best["trip_key"] == "FKB-BNX:2027-01-22|BNX-FKB:2027-01-25" and best["total_eur"] == Decimal("46.64")
    assert len(telegram.messages) == 1  # exactly one, whatever was found
    first = telegram.messages[0]["text"]
    assert "OUTBOUND" in first and "RETURN" in first and len(first.splitlines()) < 15 and "<a " not in first
    assert telegram.messages[0]["reply_markup"]["inline_keyboard"][-1][0]["text"] == "Open in app"
    assert {r["source"] for r in conn.execute("SELECT source FROM runs")} == {"total", "kiwi", "tunisair", "volotea", "ryanair", "wizz"}
    assert one(conn, "SELECT status FROM runs WHERE source = 'total'") == "ok"
    assert one(conn, "SELECT count(*) FROM routes WHERE source = 'ryanair' AND status = 'active'") > 50

    again = FakeTelegram()
    runner(conn, transport=ReplayTransport(FIXTURES / "live"), telegram=again).run("recompute")
    assert len(again.messages) == 1 and again.messages[0]["text"] != first  # the next best one, never the same again


def store_tunisia(conn, out=32.0, back=43.0, now=NOW):
    db.upsert_fares(conn, [fare("BSL-NBE", "2027-01-14", out, "day", "google"), fare("NBE-BSL", "2027-01-17", back, "day", "google")], now)


def test_tunisia_alert_and_no_repeats_across_runs(conn):
    def deals(now) -> list[str]:
        telegram = FakeTelegram()
        runner(conn, now=now, telegram=telegram).run("recompute")
        return [m["text"] for m in telegram.messages]

    store_tunisia(conn, 30, 30)  # 60 €, 2 vacation days: under 1.7 times the line (100 € to Enfidha)
    first = deals(NOW)
    assert len(first) == 1 and "🇹🇳 <b>TUNISIA</b>" in first[0] and "Total <b>60 €</b>" in first[0] and "usually" not in first[0]
    assert deals(NOW + timedelta(hours=1)) == []
    store_tunisia(conn, 20.5, 30, NOW + timedelta(hours=2))  # 9.50 cheaper: not enough
    assert deals(NOW + timedelta(hours=2)) == []
    store_tunisia(conn, 20, 30, NOW + timedelta(hours=3))  # 10 cheaper
    assert len(deals(NOW + timedelta(hours=3))) == 1
    store_tunisia(conn, 60, 43, NOW + timedelta(hours=4))
    store_tunisia(conn, 20, 30, NOW + timedelta(hours=5))  # back at an already reported price
    assert deals(NOW + timedelta(hours=5)) == []


def test_tunisia_above_its_alert_price_stays_silent(conn):
    store_tunisia(conn, 60, 43)  # 103 €
    telegram = FakeTelegram()
    runner(conn, telegram=telegram).run("recompute")
    assert telegram.messages == []


def test_failed_delivery_is_not_remembered(conn):
    store_tunisia(conn, 20, 20)
    result = runner(conn, telegram=FakeTelegram(fail=True)).run("recompute")
    assert result.alerts_new == 1 and result.alerts_sent == 0
    assert one(conn, "SELECT count(*) FROM alerts_sent") == 0
    telegram = FakeTelegram()
    runner(conn, telegram=telegram).run("recompute")
    assert len(telegram.messages) == 1


def test_friends_get_their_own_alerts(conn):
    conn.execute("INSERT INTO users (id, name, telegram_chat_id) VALUES (7, 'Friend', '777'), (8, 'No chat', NULL)")
    conn.execute(
        "INSERT INTO watches (owner, name, mode, origins, dests, alert_below_eur) VALUES (7, 'F', 'tunisia', '{BSL}', '{NBE}', 80), (8, 'N', 'tunisia', '{BSL}', '{NBE}', 80)"
    )
    store_tunisia(conn, 20, 20)
    telegram = FakeTelegram()
    result = runner(conn, telegram=telegram).run("recompute")
    assert sorted(m["chat_id"] for m in telegram.messages) == ["42", "777"]
    assert "user 8 has no Telegram chat id" in result.notes


def test_one_broken_source_never_fails_the_run(conn, monkeypatch):
    monkeypatch.setattr(RyanairSource, "discover_routes", lambda *_a: (_ for _ in ()).throw(RuntimeError("boom")))
    result = runner(conn).run()
    assert result.stats["ryanair"].status == "failed" and "boom" in result.stats["ryanair"].last_error
    assert result.stats["wizz"].status in ("ok", "partial")
    assert one(conn, "SELECT status FROM runs WHERE source = 'total'") == "partial"


def test_breaker_stops_a_source_for_the_rest_of_the_run(conn, monkeypatch):
    calls = []

    def fail(self, *a, **k):
        calls.append(a)
        raise SourceError("down")

    monkeypatch.setattr(GoogleFlightsSource, "calendar", fail)
    result = runner(conn).run()
    assert len(calls) == 4
    assert result.stats["google"].failed >= 4 and result.stats["google"].due > 100


def test_changed_answer_shape_counts_as_error_not_crash(conn, monkeypatch):
    monkeypatch.setattr(GoogleFlightsSource, "calendar", lambda *_a, **_k: {}["missing"])
    result = runner(conn).run()
    assert "unexpected answer" in result.stats["google"].last_error


def test_calendar_refused_falls_back_to_result_pages(conn, monkeypatch):
    monkeypatch.setattr(GoogleFlightsSource, "calendar", lambda *_a, **_k: (_ for _ in ()).throw(SourceBlocked("refused")))
    asked = []

    def page(self, origin, dest, day, **_kw):
        asked.append((origin, dest, day))
        return [fare(f"{origin}-{dest}", str(day), 40, "day", "google")]

    monkeypatch.setattr(GoogleFlightsSource, "day_page", page)
    result = runner(conn).run()
    assert {("BSL", "NBE"), ("NBE", "BSL"), ("SXB", "TUN")} <= {(a, b) for a, b, _ in asked}
    assert result.stats["google"].seen > 0
    assert "google calendar incomplete, used result pages" in result.notes


def test_only_failed_tunisia_routes_use_the_page_fallback(conn, monkeypatch):
    def calendar(self, origin, dest, start, end, **_kw):
        if (origin, dest) == ("BSL", "NBE"):
            raise SourceError("calendar error [13] (intermittent)")
        return [fare(f"{origin}-{dest}", "2027-01-13", 60, "day", "google")] if dest in ("TUN", "NBE") and origin == "SXB" else []

    asked = set()

    def page(self, origin, dest, day, **_kw):
        asked.add((origin, dest))
        return []

    monkeypatch.setattr(GoogleFlightsSource, "calendar", calendar)
    monkeypatch.setattr(GoogleFlightsSource, "day_page", page)
    runner(conn).run()
    assert ("BSL", "NBE") in asked and ("SXB", "TUN") not in asked


def test_recorded_google_answers_parse():
    """Live recording of 2026-11-30: half of the calendars answered, pages filled the gaps."""
    for path in (FIXTURES / "live_google").glob("google_*.json"):
        body = json.loads(path.read_text())["body"]
        if "GetCalendarGraph" in path.name:
            try:
                prices = parse_calendar(body)
            except SourceError:
                continue
            assert prices
        else:
            assert parse_page(body) or suggested_dates(body)


def test_source_health_alert_after_three_failures_and_recovery(conn):
    events = [db.update_source_health(conn, "wizz", False, "x", NOW, 3) for _ in range(2)]
    assert events == [None, None]
    assert db.update_source_health(conn, "wizz", False, "x", NOW, 3) == "down"
    db.set_health_alerted(conn, "wizz", True)
    assert db.update_source_health(conn, "wizz", False, "x", NOW, 3) is None
    assert db.update_source_health(conn, "wizz", True, "", NOW, 3) == "recovered"
    db.set_health_alerted(conn, "wizz", False)
    assert db.update_source_health(conn, "wizz", True, "", NOW, 3) is None


def test_time_budget_is_respected(conn):
    ticks = iter(range(0, 10_000_000, 100))  # every look at the clock costs 100 s
    r = Runner(
        conn, ENV, now=NOW, telegram=FakeTelegram(), transport=ReplayTransport(FIXTURES / "live"), sleep=lambda _s: None, clock=lambda: next(ticks)
    )
    result = r.run()
    assert sum(s.done for s in result.stats.values()) < 10


def test_candidate_route_is_promoted_by_its_first_direct_fare(conn):
    assert one(conn, "SELECT status FROM routes WHERE origin = 'FRA' AND dest = 'TUN'") == "candidate"
    db.upsert_fares(conn, [fare("FRA-TUN", "2027-02-03", 70, "day", "google")], NOW)
    db.refresh_routes_from_fares(conn, NOW)
    row = conn.execute("SELECT status, weekdays FROM routes WHERE origin = 'FRA' AND dest = 'TUN'").fetchone()
    assert row == {"status": "active", "weekdays": [3]}
    db.refresh_routes_from_fares(conn, NOW + timedelta(days=100))
    assert one(conn, "SELECT status FROM routes WHERE origin = 'FRA' AND dest = 'TUN'") == "candidate"


def test_cleanup_deletes_only_departed_fares(conn):
    db.upsert_fares(conn, [fare("BSL-NBE", "2026-01-01", 30), fare("BSL-NBE", "2027-02-03", 30)], NOW)
    assert cleanup.purge(conn, NOW, 90) == 1
    assert one(conn, "SELECT count(*) FROM fare_history") == 1


def test_inactive_watch_loses_its_cached_trips(conn):
    store_tunisia(conn)
    runner(conn).run("recompute")
    assert one(conn, "SELECT count(*) FROM trip_cache WHERE watch_id = 1") == 1
    conn.execute("UPDATE watches SET active = false")
    runner(conn).run("recompute")
    assert one(conn, "SELECT count(*) FROM trip_cache") == 0


def test_transport_for_unknown_requests_is_an_empty_answer_not_an_error(conn):
    result = runner(conn, transport=ReplayTransport(FIXTURES / "nothing")).run()
    assert result.stats["google"].status == "ok" and result.stats["google"].seen == 0


# --- World -------------------------------------------------------------------------------------------


class KiwiWorld(httpx.BaseTransport):
    """Answers sweeps and detail searches from the recordings of 2026-12-01."""

    def __init__(self, returns: str = "ZAG") -> None:
        load = lambda n: json.loads((FIXTURES / "new_sources" / f"{n}.json").read_text())  # noqa: E731
        self.sweeps = {"near": load("kiwi_sweep_near"), "mid": load("kiwi_sweep_mid"), "far": load("kiwi_sweep_far")}
        self.returns = load(f"kiwi_returns_{returns}")
        self.asked: list[dict] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.skypicker.com":
            return ReplayTransport(FIXTURES / "nothing").handle_request(request)
        body = json.loads(request.read())
        search = body["variables"]["search"]["itinerary"]
        self.asked.append(search)
        if "OnePerCity" in str(request.url):
            band = "near" if "destination" not in search else "far" if search["nightsCount"]["start"] >= 7 else "mid"
            return httpx.Response(200, json=self.sweeps[band], request=request)
        if "SearchReturn" in str(request.url):
            return httpx.Response(200, json=self.returns, request=request)
        return ReplayTransport(FIXTURES / "nothing").handle_request(request)


def world_only(conn, visited: bool = False):
    conn.execute("UPDATE watches SET active = (mode = 'world')")
    if not visited:
        conn.execute("DELETE FROM visited")
    conn.execute("""INSERT INTO app_settings (key, value) VALUES ('max_requests', '{"kiwi": 100}')""")


def test_sweeps_fill_the_world(conn):
    world_only(conn)
    conn.execute("DELETE FROM airports WHERE iata IN ('BKK')")
    transport = KiwiWorld()
    result = runner(conn, transport=transport, only=["kiwi"]).run()
    assert result.stats["kiwi"].failed == 0 and len(transport.asked) == 8  # a few per run, the rest later
    assert one(conn, "SELECT count(DISTINCT dest) FROM city_offers") > 60
    assert one(conn, "SELECT count(*) FROM city_month_daily") > 60
    rows = conn.execute("SELECT * FROM trip_cache ORDER BY deal_score DESC NULLS LAST").fetchall()
    assert rows and {r["kind"] for r in rows} == {"offer"}
    tunisian = {r["iata"] for r in conn.execute("SELECT iata FROM airports WHERE country_code = 'TN'")}
    for r in rows:
        rated = r["expected_eur"] is not None and r["expected_eur"] > 0 and r["deal_pct"] is not None
        assert rated is (r["dest_in"] not in tunisian)  # no trips to Tunisia stored yet, so nothing is usual there
        assert r["out_fare_ids"] == [] and len(r["offer"]) == 2
        if r["band"] == "far":
            assert 5 <= r["vacation_days"] <= 8
        if r["band"] == "near":
            assert 2 <= r["nights"] <= 4
    assert result.alerts_sent == 0  # no message for prices without flights


def test_sweeps_are_spread_and_come_back_daily(conn):
    world_only(conn)

    def keys():
        return {r["task_key"] for r in conn.execute("SELECT task_key FROM fetch_state WHERE task_key LIKE 'kiwi:sweep:%' AND last_ok_at IS NOT NULL")}

    for hour in range(3):
        runner(conn, transport=KiwiWorld(), only=["kiwi"], now=NOW + timedelta(hours=hour)).run()
        assert len(keys()) == 8 * (hour + 1)


def test_a_lead_is_looked_up_reported_once_and_shown_with_its_flights(conn):
    world_only(conn)
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('world_sweeps_per_run', '0'), ('world_details_per_run', '1')")
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('cheap_base_eur', '30')")  # Zagreb for 43 €: a deal on a line 10 € higher
    db.save_offers(conn, "kiwi:sweep:near:0:x", [zag_offer(43)], NOW)
    telegram = FakeTelegram()
    runner(conn, telegram=telegram, transport=KiwiWorld(), only=["kiwi"]).run()  # ranks the offer
    assert one(conn, "SELECT kind FROM trip_cache") == "offer" and telegram.messages == []
    transport = KiwiWorld()
    runner(conn, telegram=telegram, transport=transport, only=["kiwi"], now=NOW + timedelta(hours=1)).run()
    (asked,) = transport.asked
    assert asked["destination"]["ids"] == ["Station:airport:ZAG"] and asked["outboundDepartureDate"]["start"].startswith("2027-01-23")
    trip = conn.execute("SELECT * FROM trip_cache ORDER BY total_eur LIMIT 1").fetchone()
    assert (trip["kind"], trip["total_eur"], trip["stops"]) == ("bundle", 43, 0)
    halves = conn.execute(
        "SELECT origin, dest, price_eur, bundle, booking_url, duration_min FROM fares WHERE id = ANY(%s) ORDER BY dep_date",
        (trip["out_fare_ids"] + trip["ret_fare_ids"],),
    ).fetchall()
    assert [(h["origin"], h["dest"]) for h in halves] == [("BSL", "ZAG"), ("ZAG", "BSL")]
    assert sum(h["price_eur"] for h in halves) == 43 and len({h["booking_url"] for h in halves}) == 1 and halves[0]["duration_min"] == 90
    assert "return=2027-01-25" in halves[0]["booking_url"]
    assert len(telegram.messages) == 1 and "<b>EUROPE</b>" in telegram.messages[0]["text"]  # Zagreb, 43 €, half a vacation day
    ((book,), (app,)) = telegram.messages[0]["reply_markup"]["inline_keyboard"]
    assert book["text"] == "Book trip" and "kiwi.com/deep" in book["url"] and app["url"].startswith("https://app.example/trip?watch=")
    quiet = FakeTelegram()
    runner(conn, telegram=quiet, transport=KiwiWorld(), only=["kiwi"], now=NOW + timedelta(hours=2)).run()
    assert quiet.messages == []


def test_seeded_visited_places_are_never_looked_up_nor_reported(conn):
    assert {r["metro"] for r in conn.execute("SELECT metro FROM visited")} == {"hu:budapest", "ro:bucharest", "hr:zagreb"}
    assert {r["iata"] for r in conn.execute("SELECT iata FROM airports WHERE metro = 'ro:bucharest'")} >= {"OTP"}
    world_only(conn, visited=True)
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('world_sweeps_per_run', '0'), ('world_details_per_run', '1')")
    db.save_offers(conn, "kiwi:sweep:near:0:x", [zag_offer(43)], NOW)
    telegram, transport = FakeTelegram(), KiwiWorld()
    runner(conn, telegram=telegram, transport=transport, only=["kiwi"]).run()
    runner(conn, telegram=telegram, transport=transport, only=["kiwi"], now=NOW + timedelta(hours=1)).run()
    assert transport.asked == [] and telegram.messages == []
    assert one(conn, "SELECT count(*) FROM trip_cache WHERE dest_in = 'ZAG'") == 1  # still shown in the app, dimmed there


def zag_offer(price):
    from flight_tracker.models import Offer

    return Offer(
        task_key="kiwi:sweep:near:0:x",
        origin="BSL",
        dest="ZAG",
        dep_date=date(2027, 1, 23),
        dep_time=None,
        ret_date=date(2027, 1, 25),
        nights=2,
        price_eur=Decimal(price),
    )


def test_a_sweep_price_that_does_not_exist_disappears(conn):
    world_only(conn)
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('world_sweeps_per_run', '0')")
    db.save_offers(conn, "kiwi:sweep:near:0:x", [zag_offer(20)], NOW)
    runner(conn, transport=KiwiWorld(), only=["kiwi"]).run()
    runner(conn, transport=KiwiWorld(), only=["kiwi"], now=NOW + timedelta(hours=1)).run()
    assert one(conn, "SELECT count(*) FROM city_offers") == 0  # the cheapest real ticket costs 43
    assert one(conn, "SELECT min(total_eur) FROM trip_cache") == 43


def test_return_tickets_never_mix_with_one_way_prices(conn):
    half = fare("BSL-ZAG", "2027-01-23", 21.5, "b:x", "kiwi", flight_no="FR5870", carrier="FR", bundle="x").model_copy(update={"dep_time": None})
    single = fare("BSL-ZAG", "2027-01-23", 40, "@1955", "ryanair", flight_no="FR5870", carrier="FR")
    back = fare("ZAG-BSL", "2027-01-25", 21.5, "b:x", "kiwi", flight_no="FR2189", carrier="FR", bundle="x")
    db.upsert_fares(conn, [half, single, back], NOW)
    db.merge_fares(conn, NOW)
    config = db.load_config(conn)
    assert [(x.price, x.source) for x in db.load_legs(conn, config, NOW)] == [(40, "ryanair")]
    ((a, b),) = db.load_bundles(conn, config, NOW)
    assert (a.price, b.price) == (Decimal("21.5"), Decimal("21.5"))
    assert db.cheapest_by_route(conn, NOW.date())[0] == {("BSL", "ZAG"): 40}
    db.snapshot_medians(conn, NOW)
    assert [r["median_price"] for r in conn.execute("SELECT median_price FROM route_month_daily")] == [40]
    db.retire_search(conn, "kiwi", ["BSL"], None, date(2027, 1, 1), date(2027, 1, 31), [], max_stops=2)
    assert one(conn, "SELECT count(*) FROM fares WHERE active") == 3
    assert db.retire_bundles(conn, "ZAG", ["BSL"], date(2027, 1, 23), date(2027, 1, 25), ["other"]) == 2
    assert db.load_bundles(conn, config, NOW) == []


def test_an_unknown_airport_gets_the_time_zone_of_its_neighbour(conn):
    from flight_tracker.models import Station

    conn.execute("DELETE FROM airports WHERE iata = 'HKT'")
    s = Station(iata="HKT", name="Phuket", city="Phuket", country="Thailand", country_code="TH", lat=8.11, lon=98.31)
    assert db.add_stations(conn, [s, s]) == ["HKT"] and db.add_stations(conn, [s]) == []
    assert one(conn, "SELECT tz FROM airports WHERE iata = 'HKT'") == "Asia/Bangkok"


def test_usual_prices_come_from_the_database(conn):
    db.upsert_fares(conn, [fare("BSL-BCN", f"2027-02-{d:02d}", 20 + d) for d in range(1, 21)] + [fare("BCN-BSL", "2027-02-07", 50)], NOW)
    db.save_offers(conn, "kiwi:sweep:near:0:x", [zag_offer(80)], NOW)
    db.snapshot_medians(conn, NOW)
    db.snapshot_offers(conn, NOW)
    db.snapshot_offers(conn, NOW + timedelta(days=1))
    prior = Prior(base=(50, 50, 50), per_km=(0, 0, 0))
    stats = db.deal_stats(conn, ["BSL"], prior, NOW)
    assert stats.leg_country["ES", 2, "out"] == Sample(30.5 / 25, 20)  # half of 50 per direction
    assert (stats.leg_country["ES", 2, "back"].median, stats.leg_route["BSL", "BCN", 2].count) == (2.0, 1)
    assert (stats.trip_country["HR", 1].median, stats.trip_route["ZAG", 1]) == (1.6, Sample(80, 2))
    assert len(db.calibration_points(conn, ["BSL"])) == 1


def test_the_database_uses_the_same_prior_as_the_engine(conn):
    """One-way fares at exactly half the prior have factor 1, near and far."""
    from flight_tracker.geo import distance_km

    prior, airports = Prior(), db.load_airports(conn)
    for dest in ("BCN", "DXB", "JFK"):
        half = prior.price(distance_km(airports["BSL"], airports[dest])) / 2
        db.upsert_fares(conn, [fare(f"BSL-{dest}", "2027-02-05", round(half, 2))], NOW)
    stats = db.deal_stats(conn, ["BSL"], prior, NOW)
    assert {cc: round(s.median, 3) for (cc, _, _), s in stats.leg_country.items()} == {"ES": 1.0, "AE": 1.0, "US": 1.0}


# --- Tunisia: usual and lowest prices ----------------------------------------------------------------


def stored_month(conn, now=NOW):
    """Out 40 to 60 euros, back 50: every stored trip costs 90 to 110."""
    outs = [fare("BSL-NBE", f"2027-01-{d:02d}", 40 + d, "day", "google") for d in range(1, 21)]
    db.upsert_fares(conn, outs + [fare("NBE-BSL", f"2027-01-{d:02d}", 50, "day", "google") for d in range(1, 26)], now)


def tunisia_stats(conn, now=NOW):
    return db.deal_stats(conn, ["BSL"], Prior(), now)


def test_tunisia_medians_come_from_stored_trips(conn):
    stored_month(conn)
    assert tunisia_stats(conn).tunisia_route == {}
    runner(conn).run("recompute")
    stats = tunisia_stats(conn)
    sample = stats.tunisia_route["BSL", "NBE", 1]
    stored = sorted(float(r["total_eur"]) for r in conn.execute("SELECT total_eur FROM trip_cache WHERE watch_id = 1"))
    assert 90 <= sample.median <= 110 and sample.median == pytest.approx(median(stored), abs=0.01) and sample.count >= len(stored)
    assert {m: s.count for m, s in stats.tunisia_month.items()} == dict.fromkeys((12, 1, 2), sample.count)  # a month around, over the year's end
    runner(conn, now=NOW + timedelta(hours=1)).run("recompute")  # what is stored is rated with it
    row = conn.execute("SELECT DISTINCT expected_eur::float8 AS e FROM trip_cache WHERE dest_in = 'NBE'").fetchall()
    assert [r["e"] for r in row] == [pytest.approx(sample.median, abs=0.01)]
    assert one(conn, "SELECT count(*) FROM trip_cache WHERE deal_label = 'mistake'") == 0


def test_sweep_prices_are_no_stored_trips(conn):
    stored_month(conn)
    runner(conn).run("recompute")
    before = tunisia_stats(conn).tunisia_route["BSL", "NBE", 1]
    conn.execute("UPDATE trip_cache SET kind = 'offer', offer = '[]' WHERE total_eur > 100")
    assert tunisia_stats(conn).tunisia_route["BSL", "NBE", 1].count < before.count


def test_lowest_tunisia_prices_are_those_stored_until_yesterday(conn):
    stored_month(conn)
    assert tunisia_stats(conn, NOW + timedelta(hours=23)).lowest_leg == {}
    tomorrow = NOW + timedelta(days=1)
    key = ("BSL", "NBE", 1)
    assert (tunisia_stats(conn, tomorrow).lowest_leg[key], tunisia_stats(conn, tomorrow).lowest_leg["NBE", "BSL", 1]) == (41, 50)
    db.upsert_fares(conn, [fare("BSL-NBE", "2027-01-01", 9, "day", "google"), fare("BSL-BCN", "2027-01-01", 5, "day", "google")], tomorrow)
    stats = tunisia_stats(conn, tomorrow)
    assert stats.lowest_leg[key] == 41 and ("BSL", "BCN", 1) not in stats.lowest_leg  # today's find does not compare with itself
    conn.execute("UPDATE fares SET active = false")
    assert tunisia_stats(conn, tomorrow + timedelta(days=1)).lowest_leg[key] == 9  # gone, but it was stored


def test_lowest_tickets_to_tunisia(conn):
    halves = [fare("BSL-NBE", "2027-01-05", 40, "a", "kiwi", bundle="b"), fare("NBE-BSL", "2027-01-09", 40, "a", "kiwi", bundle="b")]
    db.upsert_fares(conn, halves, NOW)
    stats = tunisia_stats(conn, NOW + timedelta(days=2))
    assert stats.lowest_ticket == {("BSL", "NBE", 1): 80} and stats.lowest_leg == {}
    offer = zag_offer(70).model_copy(update={"dest": "NBE"})
    db.save_offers(conn, "kiwi:sweep:near:0:x", [offer], NOW)
    assert tunisia_stats(conn, NOW + timedelta(days=2)).lowest_ticket["BSL", "NBE", 1] == 70


def test_a_real_tunisian_mistake_fare_is_reported_once(conn):
    conn.execute("UPDATE watches SET alert_below_eur = NULL WHERE mode = 'tunisia'")
    stored_month(conn)
    runner(conn).run("recompute")
    later = NOW + timedelta(days=2)
    stored_month(conn, later)
    # Thursday to Sunday, a week after the other departures (1 to 13 January: 91 € and up)
    cheap = [fare("BSL-NBE", "2027-01-21", 10, "day", "google"), fare("NBE-BSL", "2027-01-24", 12, "day", "google")]
    db.upsert_fares(conn, cheap, later)
    telegram = FakeTelegram()
    runner(conn, now=later, telegram=telegram).run("recompute")
    text = telegram.messages[0]["text"]
    assert "<b>MISTAKE FARE</b>, 76 % below every other date" in text and "Total <b>22 €</b>, other weeks from 91 €" in text
    runner(conn, now=later + timedelta(minutes=5), telegram=telegram).run("recompute")
    assert sum("Total <b>22 €</b>" in m["text"] for m in telegram.messages) == 1


def test_a_missing_flight_number_comes_from_another_source_of_the_same_flight(conn):
    known = fare("BSL-TUN", "2027-01-05", 50, "@1000", "google", carrier="TU", flight_no="TU713")
    db.upsert_fares(conn, [known, fare("BSL-TUN", "2027-01-05", 45, "@1000", "tunisair", carrier="TU")], NOW)
    db.merge_fares(conn, NOW)
    ids = [r["id"] for r in conn.execute("SELECT id FROM fares")]
    assert {f["flight_no"] for f in db.fares_by_id(conn, ids).values()} == {"TU713"}
