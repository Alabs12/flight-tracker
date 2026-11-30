"""Whole pipeline against a real Postgres, no network."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from conftest import FIXTURES, NOW
from helpers import fare

from flight_tracker import cleanup, db
from flight_tracker.config import Env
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
    assert one(conn, "SELECT count(*) FROM watches") == 2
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
    assert len(telegram.messages) == 11  # ten deals and one summary
    assert "€47" in telegram.messages[0]["text"] and "more deals" in telegram.messages[-1]["text"]
    assert {r["source"] for r in conn.execute("SELECT source FROM runs")} == {"total", "kiwi", "tunisair", "volotea", "ryanair", "wizz"}
    assert one(conn, "SELECT status FROM runs WHERE source = 'total'") == "ok"
    assert one(conn, "SELECT count(*) FROM routes WHERE source = 'ryanair' AND status = 'active'") > 50

    again = FakeTelegram()
    runner(conn, transport=ReplayTransport(FIXTURES / "live"), telegram=again).run("recompute")
    assert again.messages == []  # everything was already reported, including the summarised ones


def store_tunisia(conn, out=32.0, back=43.0, now=NOW):
    db.upsert_fares(conn, [fare("BSL-NBE", "2027-01-13", out, "day", "google"), fare("NBE-BSL", "2027-01-17", back, "day", "google")], now)


def test_alert_dedupe_across_runs(conn):
    def deals(now) -> list[str]:
        telegram = FakeTelegram()
        runner(conn, now=now, telegram=telegram).run("recompute")
        return [m["text"] for m in telegram.messages]

    store_tunisia(conn)
    first = deals(NOW)
    assert len(first) == 1 and "€75" in first[0] and "under your max" in first[0]
    assert deals(NOW + timedelta(hours=1)) == []
    store_tunisia(conn, 28.01, 43, NOW + timedelta(hours=2))  # 3.99 cheaper: not enough
    assert deals(NOW + timedelta(hours=2)) == []
    store_tunisia(conn, 27, 43, NOW + timedelta(hours=3))  # 5 cheaper than the alert
    assert len(deals(NOW + timedelta(hours=3))) == 1
    store_tunisia(conn, 60, 43, NOW + timedelta(hours=4))
    store_tunisia(conn, 27, 43, NOW + timedelta(hours=5))  # back at an already reported price
    assert deals(NOW + timedelta(hours=5)) == []


def test_all_time_low_and_big_drop_through_the_database(conn):
    conn.execute("UPDATE watches SET max_price_eur = 100 WHERE mode = 'tunisia'")
    for d in range(9, 0, -1):
        moment = NOW - timedelta(days=d)
        store_tunisia(conn, 70, 70, moment)
        db.snapshot_medians(conn, moment)
    store_tunisia(conn, 50, 52, NOW)
    telegram = FakeTelegram()
    runner(conn, telegram=telegram).run("recompute")
    (text,) = [m["text"] for m in telegram.messages]
    assert "all-time low" in text and "big drop" in text and "under your max" not in text
    assert "previous low €140" in text and "30-day median €140" in text


def test_failed_delivery_is_not_remembered(conn):
    store_tunisia(conn)
    result = runner(conn, telegram=FakeTelegram(fail=True)).run("recompute")
    assert result.alerts_new == 1 and result.alerts_sent == 0
    assert one(conn, "SELECT count(*) FROM alerts_sent") == 0
    telegram = FakeTelegram()
    runner(conn, telegram=telegram).run("recompute")
    assert len(telegram.messages) == 1


def test_friends_get_their_own_alerts(conn):
    conn.execute("INSERT INTO users (id, name, telegram_chat_id) VALUES (7, 'Friend', '777'), (8, 'No chat', NULL)")
    conn.execute(
        "INSERT INTO watches (owner, name, mode, origins, dests) VALUES (7, 'F', 'tunisia', '{BSL}', '{NBE}'), (8, 'N', 'tunisia', '{BSL}', '{NBE}')"
    )
    store_tunisia(conn)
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
    assert one(conn, "SELECT count(*) FROM trip_cache") == 1
    conn.execute("UPDATE watches SET active = false")
    runner(conn).run("recompute")
    assert one(conn, "SELECT count(*) FROM trip_cache") == 0


def test_transport_for_unknown_requests_is_an_empty_answer_not_an_error(conn):
    result = runner(conn, transport=ReplayTransport(FIXTURES / "nothing")).run()
    assert result.stats["google"].status == "ok" and result.stats["google"].seen == 0
