"""Shared queue, locks, merging, Neon guard and the worker loop, against a real Postgres."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import psycopg
import pytest
from conftest import FIXTURES, NOW, TEST_DB
from helpers import fare
from test_pipeline import ENV, FakeTelegram, one, runner

from flight_tracker import db
from flight_tracker.config import Env
from flight_tracker.db import direct_url
from flight_tracker.http import SourceBlocked, Throttled
from flight_tracker.replay import ReplayTransport, answer_kiwi
from flight_tracker.runner import Runner, RunResult, time_slots
from flight_tracker.sources.kiwi import KiwiSource
from flight_tracker.worker import Worker, WorkerConfig

pytestmark = pytest.mark.db


def env_for(worker: str, url: str = "") -> Env:
    return Env(database_url=url, telegram_bot_token="", telegram_chat_id="", web_url="", trigger="worker", worker=worker)


def worker_fixtures():
    return ReplayTransport(FIXTURES / "worker")


# --- leases ------------------------------------------------------------------------------------------


def test_two_concurrent_workers_never_get_the_same_task(conn):
    keys = [f"kiwi:task:{i}" for i in range(200)]
    got: dict[str, list[str]] = {"a": [], "b": []}
    start = threading.Barrier(2)

    def work(name: str) -> None:
        with db.connect(TEST_DB) as mine:
            start.wait()
            for i in range(0, len(keys), 5) if name == "a" else range(len(keys) - 5, -1, -5):  # from both ends
                got[name] += db.lease_tasks(mine, [(k, None) for k in keys[i : i + 5]], name, NOW, 15)

    threads = [threading.Thread(target=work, args=(n,)) for n in got]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not set(got["a"]) & set(got["b"])
    assert sorted(got["a"] + got["b"]) == sorted(keys)
    assert got["a"] and got["b"]


def test_a_row_being_leased_is_skipped_not_waited_for(conn):
    db.lease_tasks(conn, [("x", None)], "setup", NOW, 15)
    db.release_leases(conn, "setup")
    with db.connect(TEST_DB) as other, other.transaction():
        other.execute("SELECT 1 FROM fetch_state WHERE task_key = 'x' FOR UPDATE")
        conn.execute("SET statement_timeout = '2s'")
        assert db.lease_tasks(conn, [("x", None), ("y", None)], "me", NOW, 15) == {"y"}


def test_expired_lease_of_a_crashed_worker_is_free_again(conn):
    assert db.lease_tasks(conn, [("x", None)], "crashed", NOW, 15) == {"x"}
    assert db.lease_tasks(conn, [("x", None)], "me", NOW + timedelta(minutes=14), 15) == set()
    assert db.lease_tasks(conn, [("x", None)], "me", NOW + timedelta(minutes=15), 15) == {"x"}


def test_task_finished_since_planning_is_not_fetched_again(conn):
    db.save_fetch_state(conn, "x", NOW, ok=True)
    assert db.lease_tasks(conn, [("x", None)], "late", NOW, 15) == set()  # planned before the other one finished
    assert db.lease_tasks(conn, [("x", NOW)], "next", NOW + timedelta(hours=5), 15) == {"x"}


def test_lease_ends_with_the_result_and_with_the_run(conn):
    db.lease_tasks(conn, [("x", None), ("y", None)], "me", NOW, 15)
    db.save_fetch_state(conn, "x", NOW, ok=False)
    assert one(conn, "SELECT count(*) FROM fetch_state WHERE lease_owner IS NOT NULL") == 1
    db.release_leases(conn, "me")
    assert one(conn, "SELECT count(*) FROM fetch_state WHERE lease_owner IS NOT NULL") == 0


def test_two_runs_share_the_queue(conn):
    """Second run right after the first: nothing is asked twice."""
    asked: list[str] = []

    class Spy(ReplayTransport):
        def handle_request(self, request):
            asked.append(f"{request.url} {request.read().decode()}")
            return super().handle_request(request)

    conn.execute("INSERT INTO app_settings (key, value) VALUES ('max_requests', '{\"kiwi\": 400}')")
    runner(conn, transport=Spy(FIXTURES / "worker"), only=["kiwi"], env=env_for("github")).run()
    first = list(asked)
    asked.clear()
    runner(conn, transport=Spy(FIXTURES / "worker"), only=["kiwi"], env=env_for("laptop"), now=NOW + timedelta(minutes=5)).run()
    assert len(first) == len(set(first)) > 100
    assert not set(first) & set(asked)  # at most the return searches that became possible by the first run


def test_run_leaves_no_lease_behind_even_when_the_cap_ends_it(conn):
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('max_requests', '{\"kiwi\": 3}')")
    runner(conn, transport=worker_fixtures(), only=["kiwi"]).run()
    assert one(conn, "SELECT count(*) FROM fetch_state WHERE lease_owner IS NOT NULL") == 0
    assert one(conn, "SELECT count(*) FROM fetch_state WHERE last_ok_at IS NOT NULL AND task_key LIKE 'kiwi:%%'") == 3


# --- locks -------------------------------------------------------------------------------------------


def test_source_lock_keeps_the_second_run_out(conn):
    with db.connect(TEST_DB) as other:
        assert db.try_lock(other, "source:kiwi")
        result = runner(conn, transport=worker_fixtures(), only=["kiwi", "volotea"]).run()
        assert "kiwi is busy in another run" in result.notes
        assert result.stats["kiwi"].status == "skipped" and result.stats["volotea"].status == "ok"
        assert one(conn, "SELECT count(*) FROM source_health WHERE source = 'kiwi'") == 0  # not a failure
    # the connection is closed: the server released the lock
    assert runner(conn, transport=worker_fixtures(), only=["kiwi"]).run().stats["kiwi"].status == "ok"


def test_results_lock_waits_then_gives_up(conn):
    with db.connect(TEST_DB) as other:
        assert db.try_lock(other, "results")
        assert db.wait_lock(conn, "results", 1) is False
        db.unlock(other, "results")
        assert db.wait_lock(conn, "results", 1) is True


def test_two_runs_ending_together_alert_once(conn):
    db.upsert_fares(conn, [fare("BSL-NBE", "2027-01-14", 20, "day", "google"), fare("NBE-BSL", "2027-01-17", 20, "day", "google")], NOW)
    sent: list[FakeTelegram] = [FakeTelegram(), FakeTelegram()]
    start = threading.Barrier(2)

    def work(i: int) -> None:
        with db.connect(TEST_DB) as mine:
            r = runner(mine, telegram=sent[i])
            start.wait()
            r.run("recompute")

    threads = [threading.Thread(target=work, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(len(t.messages) for t in sent) == 1


def test_pooled_neon_address_becomes_direct():
    url = "postgresql://u:p%40x@ep-a-b-123-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert direct_url(url) == "postgresql://u:p%40x@ep-a-b-123.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert direct_url(TEST_DB) == TEST_DB


# --- merging -----------------------------------------------------------------------------------------

DAY = "2027-02-03"


def offer(source, price, *, dep="0835", number="U21273", carrier="U2", slot=None, route="BSL-NBE", **kw):
    f = fare(route, DAY, price, f"@{dep}", source, flight_no=number, carrier=carrier, **kw)
    return f.model_copy(update={"slot": slot or f.slot})


def legs(conn):
    db.merge_fares(conn, NOW)
    return db.load_legs(conn, db.load_config(conn), NOW)


def test_same_flight_from_two_sources_is_one_fare_at_the_cheapest_price(conn):
    db.upsert_fares(conn, [offer("kiwi", 47, slot="U21273"), offer("google", 32, slot="day")], NOW)
    (leg,) = legs(conn)
    assert (leg.price, leg.source) == (32, "google")
    assert one(conn, "SELECT array_agg(DISTINCT source ORDER BY source) FROM fares GROUP BY group_id") == ["google", "kiwi"]
    db.upsert_fares(conn, [offer("kiwi", 30, slot="U21273")], NOW + timedelta(minutes=1))
    (leg,) = legs(conn)
    assert (leg.price, leg.source) == (30, "kiwi")


def test_different_flights_days_and_routes_stay_apart(conn):
    db.upsert_fares(
        conn,
        [offer("kiwi", 47), offer("kiwi", 50, number="U21275", dep="1800"), offer("google", 40, route="BSL-TUN"),
         offer("google", 45).model_copy(update={"dep_date": date(2027, 2, 10)})],
        NOW,
    )  # fmt: skip
    assert len(legs(conn)) == 4


@pytest.mark.parametrize(("a", "b"), [("RK4182", "FR4182"), ("W47402", "W67402"), ("U20012", "U212"), ("TU 247", "tu247")])
def test_flight_numbers_are_normalised(conn, a, b):
    db.upsert_fares(conn, [offer("kiwi", 47, number=a, carrier=a[:2].upper(), slot="x"), offer("google", 40, number=b, carrier=b[:2].upper())], NOW)
    assert len(legs(conn)) == 1


def test_source_without_flight_numbers_merges_by_airline_and_minute(conn):
    """Wizz tells no flight number and only an estimated arrival; Kiwi knows both."""
    wizz = fare(
        "BSL-BUD", DAY, 25, "@2035", "wizz", carrier="W6", arr_date=date(2027, 2, 3), arr_time=datetime(1, 1, 1, 22, 0).time(), arr_estimated=True
    )
    kiwi = fare(
        "BSL-BUD", DAY, 31, "@2035", "kiwi", carrier="W4", flight_no="W42274", arr_date=date(2027, 2, 3), arr_time=datetime(1, 1, 1, 22, 20).time()
    )
    other_airline = fare("BSL-BUD", DAY, 60, "@2035", "google", carrier="U2", flight_no="U21111")
    db.upsert_fares(conn, [wizz, kiwi, other_airline], NOW)
    first, second = sorted(legs(conn), key=lambda x: x.price)
    assert (first.price, first.source, first.arr_time.isoformat()) == (25, "wizz", "22:20:00")  # cheapest price, exact arrival
    assert second.price == 60


def test_connecting_itinerary_is_not_merged_with_its_first_flight(conn):
    db.upsert_fares(
        conn,
        [offer("kiwi", 80, route="BSL-TNG", number="VY1085+VY8514", carrier="VY", stops=1, via=["BCN"], slot="c"), offer("google", 90, route="BSL-TNG", number="VY1085", carrier="VY")],
        NOW,
    )  # fmt: skip
    assert len(legs(conn)) == 2


def test_day_prices_without_a_flight_stay_their_own(conn):
    db.upsert_fares(
        conn, [fare("BSL-NBE", DAY, 31, "day", "google"), fare("BSL-NBE", DAY, 33, "day", "tunisair", carrier="TU"), offer("kiwi", 47)], NOW
    )
    assert len(legs(conn)) == 3


def test_retired_source_no_longer_sets_the_price(conn):
    db.upsert_fares(conn, [offer("kiwi", 47), offer("google", 32)], NOW)
    db.retire_search(conn, "google", ["BSL"], ["NBE"], date(2027, 2, 1), date(2027, 2, 28), [])
    (leg,) = legs(conn)
    assert (leg.price, leg.source) == (47, "kiwi")


def test_medians_count_a_flight_once(conn):
    db.upsert_fares(conn, [offer("google", 30), offer("kiwi", 90)], NOW)
    db.merge_fares(conn, NOW)
    db.snapshot_medians(conn, NOW)
    assert one(conn, "SELECT median_price FROM route_month_daily") == 30


def test_merged_flight_gives_one_trip_with_all_sources_behind_it(conn):
    db.upsert_fares(
        conn,
        [offer("kiwi", 47), offer("google", 32), offer("kiwi", 45, route="NBE-BSL", number="U21274").model_copy(update={"dep_date": date(2027, 2, 7)})],
        NOW,
    )  # fmt: skip
    runner(conn).run("recompute")
    row = conn.execute("SELECT total_eur, out_fare_ids FROM trip_cache WHERE watch_id = 1").fetchall()
    assert len(row) == 1 and row[0]["total_eur"] == 77
    sources = one(
        conn, "SELECT array_agg(DISTINCT s.source) FROM fares f JOIN fares s ON s.group_id = f.group_id WHERE f.id = %s", row[0]["out_fare_ids"][0]
    )
    assert sorted(sources) == ["google", "kiwi"]


# --- retire_search -----------------------------------------------------------------------------------


def test_retire_search_respects_what_the_question_could_have_found(conn):
    def k(dest, price, slot, dep="1900", **kw):
        return fare(f"BSL-{dest}", "2027-02-05", price, f"@{dep}", "kiwi", **kw).model_copy(update={"slot": slot})

    stored = [k("BCN", 40, "gone-cheaper"), k("MAN", 45, "missing"), k("LIS", 150, "too-dear"), k("NCE", 50, "early", dep="0700"),
              k("TNG", 70, "two-stops", stops=2), k("BCN", 60, "dearer-flight")]  # fmt: skip
    db.upsert_fares(conn, stored, NOW)
    db.retire_search(
        conn, "kiwi", ["BSL"], None, date(2027, 2, 5), date(2027, 2, 5), [k("BCN", 55, "new")],
        not_before="18:00", max_stops=1, max_price=Decimal(100),
    )  # fmt: skip
    active = {r["slot"] for r in conn.execute("SELECT slot FROM fares WHERE active")}
    assert active == {"too-dear", "early", "two-stops", "dearer-flight"}


def test_cut_off_answer_retires_nothing(conn, monkeypatch):
    pool = json.loads((FIXTURES / "worker" / "kiwi_itineraries.json").read_text())

    def cut_off(self, *a, **k):
        body = {
            "variables": {
                "search": {"itinerary": {"outboundDepartureDate": {"start": "2027-02-01", "end": "2027-03"}}},
                "filter": {"maxStopsCount": 2},
            }
        }
        from flight_tracker.sources.kiwi import parse

        return parse(answer_kiwi(body, pool))

    monkeypatch.setattr(KiwiSource, "search", cut_off)
    db.upsert_fares(conn, [offer("kiwi", 5, slot="x").model_copy(update={"dep_date": date(2026, 12, 4)})], NOW)
    runner(conn, only=["kiwi"]).run()
    assert one(conn, "SELECT active FROM fares WHERE slot = 'x'") is True


# --- Neon guard --------------------------------------------------------------------------------------


def add_runs(conn, count: int, minutes: int, every_min: int, end=NOW) -> None:
    conn.execute(
        """INSERT INTO runs (run_group, source, started_at, finished_at, status)
           SELECT gen_random_uuid(), 'total', %(e)s::timestamptz - make_interval(mins => g * %(x)s),
                  %(e)s::timestamptz - make_interval(mins => g * %(x)s) + make_interval(mins => %(m)s), 'ok' FROM generate_series(1, %(n)s) g""",
        {"e": end, "x": every_min, "m": minutes, "n": count},
    )


def test_neon_estimate_counts_idle_time_and_overlaps_once(conn):
    cfg = db.load_config(conn)
    cfg.neon_other_hours_day = 0
    at = datetime(2026, 11, 11, tzinfo=UTC)
    add_runs(conn, 24 * 10, 10, 60, end=at)  # hourly, 10 + 5 minutes
    used, projected = db.neon_estimate(conn, cfg, at)
    assert used == pytest.approx(240 * 0.25 * 0.25, abs=0.1)
    assert projected == pytest.approx(720 * 0.25 * 0.25, abs=0.5)
    add_runs(conn, 24 * 10, 10, 60, end=at)  # a second worker at exactly the same times costs nothing more
    assert db.neon_estimate(conn, cfg, at) == (used, projected)
    cfg.neon_other_hours_day = 1
    assert db.neon_estimate(conn, cfg, at)[1] == pytest.approx(projected + 30 * 0.25, abs=0.2)


def test_neon_estimate_without_runs(conn):
    used, projected = db.neon_estimate(conn, db.load_config(conn), datetime(2026, 11, 11, tzinfo=UTC))
    assert used == pytest.approx(2.5) and projected == pytest.approx(7.5)


def test_runs_are_skipped_above_the_limit_with_one_message(conn):
    add_runs(conn, 24 * 29, 59, 60)  # awake all month: about 180 CU-hours
    telegram = FakeTelegram()
    result = runner(conn, telegram=telegram, transport=worker_fixtures()).run()
    assert result.stats == {} and "skipped: Neon estimate" in result.notes[0]
    assert one(conn, "SELECT status FROM runs ORDER BY id DESC LIMIT 1") == "skipped"
    runner(conn, telegram=telegram, transport=worker_fixtures(), now=NOW + timedelta(hours=1)).run()
    assert len(telegram.messages) == 1 and "CU-hours" in telegram.messages[0]["text"]
    assert runner(conn, telegram=telegram).run("recompute").notes == []  # short and asked for by hand
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('neon_guard', 'false')")
    assert runner(conn, telegram=telegram, transport=worker_fixtures(), only=["volotea"]).run().stats["volotea"].status == "ok"


# --- worker loop -------------------------------------------------------------------------------------


class Clock:
    """Time passes only while the worker waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self.stopped = False

    def __call__(self) -> float:
        return self.now

    def is_set(self) -> bool:
        return self.stopped

    def set(self) -> None:
        self.stopped = True

    def wait(self, seconds: float) -> None:
        self.now += max(1.0, seconds)
        if self.now > 1e6:
            self.stopped = True


def test_worker_runs_end_to_end_over_fixtures(conn):
    config = WorkerConfig("my-laptop", ("kiwi", "volotea", "tunisair"), 90, True)
    options = {"now": NOW, "transport": worker_fixtures(), "telegram": FakeTelegram(), "sleep": lambda _s: None}
    conn.execute('INSERT INTO app_settings (key, value) VALUES (\'max_requests\', \'{"kiwi": 900, "volotea": 50, "tunisair": 90}\')')
    clock = Clock()
    Worker(config, env_for("ignored", TEST_DB), stop=clock, clock=clock, max_runs=2, runner_options=options).loop()
    assert clock.now == pytest.approx(90 * 60)  # at once, then one interval later
    w = conn.execute("SELECT * FROM workers").fetchone()
    assert (w["name"], w["kind"], w["interval_min"], w["last_status"]) == ("my-laptop", "worker", 90, "ok")
    assert w["sources"] == ["kiwi", "tunisair", "volotea"] and w["last_run"] == NOW
    assert {r["source"] for r in conn.execute("SELECT DISTINCT source FROM fares")} == {"kiwi", "volotea", "tunisair"}
    assert one(conn, "SELECT count(*) FROM trip_cache") > 0
    assert {r["worker"] for r in conn.execute("SELECT DISTINCT worker FROM runs")} == {"my-laptop"}


def test_worker_survives_a_missing_database_and_retries_soon():
    clock = Clock()
    config = WorkerConfig("w", ("kiwi",), 90, True)
    Worker(config, env_for("w", "postgresql://x:x@127.0.0.1:9/none_test"), stop=clock, clock=clock, max_runs=3).loop()
    assert clock.now == pytest.approx(2 * 10 * 60)


def test_worker_waits_first_when_told_so(monkeypatch):
    clock, at = Clock(), []
    w = Worker(WorkerConfig("w", ("kiwi",), 60, False), env_for("w"), stop=clock, clock=clock, max_runs=1)
    monkeypatch.setattr(w, "run_once", lambda: at.append(clock.now) or RunResult())
    w.loop()
    assert at == [3600]


def test_worker_config():
    c = WorkerConfig.load({"WORKER_NAME": " home ", "WORKER_SOURCES": "Google, kiwi", "WORKER_INTERVAL_MIN": "60", "WORKER_RUN_ON_START": "false"})
    assert c == WorkerConfig("home", ("google", "kiwi"), 60, False)
    assert WorkerConfig.load({}) == WorkerConfig("laptop", ("google", "kiwi"), 90, True)
    for bad in ({"WORKER_SOURCES": "easyjet"}, {"WORKER_INTERVAL_MIN": "5"}, {"WORKER_INTERVAL_MIN": "x"}, {"WORKER_NAME": "github"}):
        with pytest.raises(SystemExit):
            WorkerConfig.load(bad)


def test_stop_signal_ends_a_run_between_tasks(conn):
    stop = threading.Event()

    class StopAfterThree(ReplayTransport):
        def handle_request(self, request):
            if self.hits >= 2:
                stop.set()
            return super().handle_request(request)

    result = runner(conn, transport=StopAfterThree(FIXTURES / "worker"), only=["kiwi", "volotea"], should_stop=stop.is_set).run()
    assert result.stats["kiwi"].done == 3 and result.stats["volotea"].done == 0
    assert one(conn, "SELECT count(*) FROM fetch_state WHERE lease_owner IS NOT NULL") == 0
    assert one(conn, "SELECT status FROM runs WHERE source = 'total'") == "ok"


def test_database_loss_fails_the_run_instead_of_hammering_on(conn, monkeypatch):
    calls = []

    def lost(*_a, **_k):
        calls.append(1)
        raise psycopg.OperationalError("server closed the connection")

    monkeypatch.setattr(db, "upsert_fares", lost)
    with pytest.raises(psycopg.OperationalError):
        Runner(conn, ENV, now=NOW, transport=worker_fixtures(), telegram=FakeTelegram(), sleep=lambda _s: None).run()
    assert len(calls) == 1


# --- retries between regular runs --------------------------------------------------------------------


class Script(Worker):
    """Runs, locks and time without a database: `results` are the answers of the runs, `locked` says when a lock is taken."""

    def __init__(self, clock, results, locked=lambda _name, _now: False, sources=("google", "kiwi"), interval=90, max_runs=2):
        super().__init__(WorkerConfig("w", sources, interval, True), env_for("w"), stop=clock, clock=clock, max_runs=max_runs)
        self.answers, self.locked = list(results), locked
        self.ran: list[tuple[float, tuple[str, ...]]] = []  # (minute, sources)
        self.probed: list[tuple[float, str]] = []
        self.retried: list[bool] = []  # per run: was it a retry

    def run_once(self, sources=None, *, retry=False):
        self.ran.append((self.clock() / 60, tuple(sources or ("all",))))
        self.retried.append(retry)
        return self.answers.pop(0) if self.answers else RunResult()

    def _free(self, names):
        self.probed += [(self.clock() / 60, n) for n in names]
        return {n for n in names if not self.locked(n, self.clock() / 60)}


def test_busy_source_is_tried_every_5_minutes_until_free_then_run_alone(caplog):
    caplog.set_level("INFO")
    w = Script(Clock(), [RunResult(busy=["kiwi"])], locked=lambda _n, now: now < 13)
    w.loop()
    assert w.probed == [(5, "kiwi"), (10, "kiwi"), (15, "kiwi")]
    assert w.ran == [(0, ("all",)), (15, ("kiwi",)), (90, ("all",))]  # the regular schedule does not move
    assert w.retried == [False, True, False]  # a retry never rebuilds all trips
    lines = [r.message for r in caplog.records if r.message.startswith("retry")]
    assert lines == [f"retry kiwi: busy, attempt {n} of 6 in 5 min" for n in (1, 2, 3)] + ["retry kiwi: running now"]


def test_busy_source_is_given_up_after_30_minutes_until_the_next_regular_run(caplog):
    caplog.set_level("INFO")
    w = Script(Clock(), [RunResult(busy=["kiwi"]), RunResult(busy=["kiwi"])], locked=lambda *_a: True, max_runs=3)
    w.loop()
    assert [m for m, _ in w.probed] == [5, 10, 15, 20, 25, 30, 95, 100, 105, 110, 115, 120]  # a fresh window after each regular run
    assert [m for m, _ in w.ran] == [0, 90, 180]
    assert sum("gave up after 30 min" in r.message for r in caplog.records) == 2


def test_lock_taken_between_the_look_and_the_run_counts_as_an_attempt():
    w = Script(Clock(), [RunResult(busy=["kiwi"])] + [RunResult(busy=["kiwi"])] * 6)
    w.loop()
    assert [m for m, _ in w.ran] == [0, 5, 10, 15, 20, 25, 30, 90]


def test_sources_freed_together_share_one_run():
    w = Script(Clock(), [RunResult(busy=["google", "kiwi"])], locked=lambda n, now: n == "google" and now < 8)
    w.loop()
    assert w.ran == [(0, ("all",)), (5, ("kiwi",)), (10, ("google",)), (90, ("all",))]
    w = Script(Clock(), [RunResult(busy=["google", "kiwi"])])
    w.loop()
    assert w.ran[1] == (5, ("google", "kiwi"))


def test_throttled_source_gets_one_more_try_after_20_minutes(caplog):
    caplog.set_level("INFO")
    w = Script(Clock(), [RunResult(throttled=["google"]), RunResult(throttled=["google"]), RunResult(throttled=["google"])], max_runs=3)
    w.loop()
    assert w.ran == [(0, ("all",)), (20, ("google",)), (90, ("all",)), (110, ("google",)), (180, ("all",))]  # once per regular run
    lines = [r.message for r in caplog.records if r.message.startswith("retry")]
    assert lines[:3] == [
        "retry google: throttled, one more try in 20 min",
        "retry google: running now",
        "retry google: throttled again, waiting for the next regular run",
    ]


def test_busy_then_throttled_and_throttled_then_busy():
    w = Script(Clock(), [RunResult(busy=["google"]), RunResult(throttled=["google"])])
    w.loop()
    assert w.ran == [(0, ("all",)), (5, ("google",)), (25, ("google",)), (90, ("all",))]
    w = Script(Clock(), [RunResult(throttled=["google"])], locked=lambda _n, now: now < 22)
    w.loop()
    assert w.ran == [(0, ("all",)), (25, ("google",)), (90, ("all",))]


def test_regular_run_replaces_open_retries():
    w = Script(Clock(), [RunResult(throttled=["google"], busy=["kiwi"])], locked=lambda *_a: True, interval=15)
    w.loop()
    assert [m for m, _ in w.probed] == [5, 10] and w.ran == [(0, ("all",)), (15, ("all",))]
    assert w.retries == {}


def test_failed_retry_is_dropped_and_a_stop_ends_the_waiting():
    w = Script(Clock(), [RunResult(busy=["kiwi"]), None])
    w.loop()
    assert [m for m, _ in w.ran] == [0, 5, 90]
    clock = Clock()
    w = Script(clock, [RunResult(busy=["kiwi"])], locked=lambda *_a: clock.set() or False)
    w.loop()
    assert [m for m, _ in w.ran] == [0]  # stopped while looking at the lock


def test_once_does_not_wait_for_retries():
    w = Script(Clock(), [RunResult(busy=["kiwi"])], max_runs=1)
    w.loop()
    assert w.probed == [] and len(w.ran) == 1


def test_looking_at_a_lock_neither_holds_it_nor_needs_the_database(conn, caplog):
    w = Worker(WorkerConfig("w", ("google", "kiwi"), 90, True), env_for("w", TEST_DB))
    with db.connect(TEST_DB) as other:
        assert db.try_lock(other, "source:kiwi")
        assert w._free(["google", "kiwi"]) == {"google"}
    assert w._free(["google", "kiwi"]) == {"google", "kiwi"}
    assert db.try_lock(conn, "source:kiwi") and db.try_lock(conn, "source:google")
    gone = Worker(WorkerConfig("w", ("kiwi",), 90, True), env_for("w", "postgresql://x:x@127.0.0.1:9/none_test"))
    assert gone._free(["kiwi"]) == set()
    assert "retry kiwi: no database connection" in caplog.text


def test_worker_runs_the_busy_source_once_the_lock_is_free(conn):
    """The whole way with a real lock: Kiwi is held by another run for 12 minutes."""
    options = {"now": NOW, "transport": worker_fixtures(), "telegram": FakeTelegram(), "sleep": lambda _s: None}
    clock = Clock()
    with db.connect(TEST_DB) as other:
        assert db.try_lock(other, "source:kiwi")

        class Releasing(Worker):
            def _free(self, names):
                if clock.now >= 12 * 60:
                    db.unlock(other, "source:kiwi")
                return super()._free(names)

        Releasing(
            WorkerConfig("w", ("kiwi", "volotea"), 90, True), env_for("w", TEST_DB), stop=clock, clock=clock, max_runs=2, runner_options=options
        ).loop()
    runs = conn.execute("SELECT source, status, tasks_done FROM runs WHERE source <> 'total' ORDER BY id").fetchall()
    assert [(r["source"], r["status"] != "skipped") for r in runs[:3]] == [("kiwi", False), ("volotea", True), ("kiwi", True)]
    w = conn.execute("SELECT sources FROM workers").fetchone()
    assert w["sources"] == ["kiwi", "volotea"]


def test_retry_run_announces_all_sources_of_the_worker(conn):
    runner(conn, transport=worker_fixtures(), only=["volotea"], announce=("kiwi", "volotea"), env=env_for("w")).run()
    assert one(conn, "SELECT sources FROM workers WHERE name = 'w'") == ["kiwi", "volotea"]
    assert one(conn, "SELECT count(*) FROM runs WHERE source = 'kiwi'") == 0


@pytest.mark.parametrize(("error", "expected"), [(Throttled("calendar error [13]"), ["google"]), (SourceBlocked("403"), [])])
def test_run_tells_which_sources_were_throttled(conn, monkeypatch, error, expected):
    from flight_tracker.sources.google_flights import GoogleFlightsSource

    def refuse(*_a, **_k):
        raise error

    monkeypatch.setattr(GoogleFlightsSource, "calendar", refuse)
    monkeypatch.setattr(GoogleFlightsSource, "day_page", lambda *_a, **_k: [])
    result = runner(conn, transport=worker_fixtures(), only=["google"]).run()
    assert result.throttled == expected and result.busy == []


def test_run_tells_which_sources_were_busy(conn):
    with db.connect(TEST_DB) as other:
        db.try_lock(other, "source:kiwi")
        result = runner(conn, transport=worker_fixtures(), only=["kiwi", "volotea"]).run()
    assert (result.busy, result.throttled) == (["kiwi"], [])


# --- routes that are not served, time slots ----------------------------------------------------------


class NoSchedules(ReplayTransport):
    """Volotea answers 404 for every schedule file."""

    def handle_request(self, request):
        if "/schedule/" in request.url.path:
            return httpx.Response(404, text="", request=request)
        return super().handle_request(request)


def test_unserved_routes_become_inactive_without_errors(conn):
    db.upsert_fares(conn, [fare("SXB-TLS", "2027-02-05", 30, source="volotea"), fare("TLS-SXB", "2027-02-07", 30, source="volotea")], NOW)
    routes = [("SXB", f"AA{c}") for c in "ABCDEF"]  # more than the breaker threshold
    for o, d in routes:
        conn.execute("INSERT INTO routes (origin, dest, source, status) VALUES (%s, %s, 'volotea', 'active')", (o, d))
    db.save_fetch_state(conn, "discover:volotea:SXB", NOW, ok=True)
    conn.execute("INSERT INTO routes (origin, dest, source, status) VALUES ('SXB', 'TLS', 'volotea', 'active'), ('TLS', 'SXB', 'volotea', 'active')")
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('max_requests', '{\"volotea\": 50}')")
    result = runner(conn, transport=NoSchedules(FIXTURES / "worker"), only=["volotea"]).run()
    stats = result.stats["volotea"]
    assert (stats.status, stats.failed, stats.last_error) == ("ok", 0, "")
    assert one(conn, "SELECT count(*) FROM routes WHERE source = 'volotea' AND status = 'active'") == 0
    assert one(conn, "SELECT count(*) FROM fares WHERE active") == 0  # both directions
    assert one(conn, "SELECT fail_streak FROM source_health WHERE source = 'volotea'") == 0

    class Counting(NoSchedules):
        asked = 0

        def handle_request(self, request):
            self.asked += "/schedule/" in request.url.path
            return super().handle_request(request)

    again = Counting(FIXTURES / "worker")
    runner(conn, transport=again, only=["volotea"], now=NOW + timedelta(hours=13)).run()
    assert again.asked == 0  # inactive routes are not asked again ...
    runner(conn, transport=again, only=["volotea"], now=NOW + timedelta(days=8)).run()
    assert again.asked == 2  # ... until the weekly discovery lists them (TLS and BOD in the recording)


def test_time_slots_guarantee_a_minimum():
    from flight_tracker.config import AppConfig

    slots = time_slots(AppConfig().source_shares, 420, 45)
    assert sum(slots.values()) == pytest.approx(420)
    assert {n: round(s) for n, s in slots.items()} == {"kiwi": 165, "google": 60, "tunisair": 45, "volotea": 45, "ryanair": 60, "wizz": 45}
    assert time_slots({"kiwi": 0.45, "google": 0.15}, 420, 45) == pytest.approx({"kiwi": 315, "google": 105})
    assert time_slots({"a": 0.9, "b": 0.1}, 60, 45) == pytest.approx({"a": 30, "b": 30})  # budget too small: equal parts
    assert time_slots({}, 100, 10) == {}


class SlowClock:
    """Every request costs `seconds`; requests of one source may cost more."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def slow_run(conn, cost, **kw):
    clock = SlowClock()

    class Slow(ReplayTransport):
        def handle_request(self, request):
            clock.now += next((s for host, s in cost.items() if host in request.url.host), 5)
            return super().handle_request(request)

    conn.execute("INSERT INTO app_settings (key, value) VALUES ('google_detail_pages', '0') ON CONFLICT DO NOTHING")
    return runner(conn, transport=Slow(FIXTURES / "worker"), clock=clock, **kw).run(), clock


def test_no_source_is_starved_when_everything_is_slow(conn):
    """The case of the first GitHub run: the sources in front use up all their time."""
    result, clock = slow_run(conn, {"skypicker": 6, "google": 12, "tunisair": 5, "volotea": 5})
    assert all(result.stats[n].done + result.stats[n].failed > 0 for n in result.stats)
    assert result.stats["kiwi"].done >= 20
    assert clock.now <= 480 + 45 + 15


def test_overrun_of_one_source_does_not_eat_the_minimum_of_the_next(conn):
    result, clock = slow_run(conn, {"google": 170})  # one request far beyond its slot
    assert result.stats["tunisair"].done >= 5
    assert result.stats["volotea"].done + result.stats["ryanair"].done + result.stats["wizz"].done > 0
    assert clock.now < 600


def test_unused_time_moves_on_to_the_next_source(conn):
    with db.connect(TEST_DB) as other:
        db.try_lock(other, "source:kiwi")  # Kiwi is busy elsewhere: its 165 s go to Google (own slot: 60 s = 5 requests)
        result, _ = slow_run(conn, {"google": 12})
    assert result.stats["kiwi"].done == 0 and result.stats["google"].done >= 15
