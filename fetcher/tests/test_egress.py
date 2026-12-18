"""Network transfer: measuring it, rebuilding only what changed, messages from stored trips, the monthly guard."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from conftest import NOW
from helpers import fare, world
from test_pipeline import FakeTelegram, one, runner
from test_world import engine, wctx  # noqa: F401  (fixture)

import flight_tracker.runner as runner_module
import flight_tracker.world as world_module
from flight_tracker import db
from flight_tracker.deals import Stats
from flight_tracker.models import Offer
from flight_tracker.runner import TUNISIA_TASKS, Runner
from flight_tracker.world import build_world, prune

pytestmark = pytest.mark.db


# --- measuring ---------------------------------------------------------------------------------------


def test_every_result_is_counted_per_function(conn):
    meter = db.meter_of(conn)
    before = meter.copy()
    db.load_watches(conn)
    conn.execute("SELECT repeat('x', 1000) AS a FROM generate_series(1, 10)")
    used = meter.since(before)
    assert used.by_caller["db.load_watches"].rows == 3
    other = used.by_caller["other"]  # asked from here, not from the package
    assert (other.queries, other.rows) == (1, 10)
    assert 10 * (1000 + 7 + 4) <= other.bytes < 10 * (1000 + 7 + 4) + 200
    assert used.total == used.by_caller["db.load_watches"].bytes + other.bytes
    assert "db.load_watches" in used.summary() and "kB" in used.summary()


def test_a_run_stores_what_it_read(conn):
    result = runner(conn).run("recompute")
    stored = one(conn, "SELECT egress_bytes FROM runs WHERE source = 'total' ORDER BY id DESC LIMIT 1")
    assert stored == result.egress.total > 1000
    assert one(conn, "SELECT bytes FROM egress_daily WHERE reader = 'fetcher'") == stored


def test_monthly_estimate_projects_the_pace_of_the_last_week(conn):
    for day in range(1, 11):
        db.add_egress(conn, datetime(2026, 12, day, 12, tzinfo=UTC), 100_000_000, 10)
    used, projected = db.egress_estimate(conn, datetime(2026, 12, 10, 12, tzinfo=UTC))
    assert used == 1_000_000_000
    # 700 MB since 4 December 00:00 (6.5 days), 21.5 days left
    assert projected == pytest.approx(1e9 + 700e6 / 6.5 * 21.5, rel=1e-6)
    assert db.egress_estimate(conn, datetime(2027, 1, 1, 1, tzinfo=UTC))[0] == 0  # a new month


# --- what travels -------------------------------------------------------------------------------------


def test_packed_legs_are_exactly_the_legs(conn):
    db.upsert_fares(
        conn,
        [
            fare("BSL-BCN", "2027-01-08", 40.5, "@1905", arr_date=date(2027, 1, 8), arr_time=time(20, 55, 30), duration_min=110),
            fare("BCN-BSL", "2027-01-10", 45, "day", "google", dep_not_before=time(18)),
            fare(
                "FKB-JFK",
                "2027-02-01",
                399.99,
                "@2310s",
                "kiwi",
                stops=1,
                via=["IST"],
                separate_tickets=True,
                overnight_layover=True,
                arr_date=date(2027, 2, 2),
                arr_time=time(9, 5),
            ),
        ],
        NOW,
    )
    detailed = db.load_legs(conn, db.load_config(conn), NOW)
    lean = db.load_legs(conn, db.load_config(conn), NOW, staged=True, details=False)
    assert lean == [replace(x, carrier="", source="") for x in detailed] and len(lean) == 3


def test_packed_sweep_prices_are_exactly_the_prices(conn):
    offers = [
        Offer(
            task_key="kiwi:sweep:near:w1",
            origin="BSL",
            dest="TIA",
            dep_date=date(2026, 12, 4),
            dep_time=time(18, 5),
            ret_date=date(2026, 12, 7),
            ret_time=None,
            nights=3,
            price_eur=Decimal("99.90"),
        )
    ]
    db.save_offers(conn, "kiwi:sweep:near:w1", offers, NOW)
    assert db.load_offers(conn, NOW, config=db.load_config(conn)) == [offers[0].model_copy(update={"task_key": "", "max_stops": 2})]


def test_only_the_state_of_planned_tasks_travels_and_stays_exact(conn):
    seen = datetime(2026, 11, 30, 9, 40, 12, 345678, tzinfo=UTC)
    db.save_fetch_state(conn, "a", seen, ok=True, count=3)
    db.save_fetch_state(conn, "b", seen, ok=False)
    assert db.load_fetch_state(conn, ["a", "x"]) == {"a": {"last_ok_at": seen, "fails": 0, "last_count": 3}}
    assert set(db.load_fetch_state(conn)) == {"a", "b"}


# --- rebuilding only what changed ------------------------------------------------------------------


FRI_SUN = [("2026-12-04", "2026-12-05", "2026-12-06"), ("2026-12-11", "2026-12-12", "2026-12-13"), ("2027-01-08", "2027-01-09", "2027-01-10")]


def store_world(conn, now=NOW):
    fares = [
        fare("BSL-NBE", "2027-01-14", 60, "@1900", "google"),
        fare("NBE-BSL", "2027-01-17", 70, "@2000", "google"),
        fare("SXB-TUN", "2026-12-10", 80, "@1830", "tunisair"),
        fare("TUN-SXB", "2026-12-13", 75, "@1600", "tunisair"),
    ]
    for i, (fri, sat, sun) in enumerate(FRI_SUN):
        fares += [
            fare("BSL-BCN", fri, 40 + i, "@1900"),
            fare("BCN-BSL", sun, 45 + i, "@2000"),
            fare("FKB-STN", fri, 20 + i, "@1830"),
            fare("STN-FKB", sun, 25 + i, "@2100"),
            fare("STN-DUB", sat, 15 + i, "@0900"),
            fare("DUB-STN", sun, 18 + i, "@1200"),
            fare("BSL-BUD", fri, 30 + i, "@1845", "wizz"),
            fare("BUD-BSL", sun, 35 + i, "@1930", "wizz"),
            fare("SXB-OPO", fri, 50 + i, "@1900", "volotea"),
            fare("OPO-SXB", sun, 55 + i, "@2030", "volotea"),
        ]
    db.upsert_fares(conn, fares, now)
    for dest, price in (("TIA", 120), ("DUB", 110), ("BCN", 95)):
        offer = Offer(
            task_key="kiwi:sweep:near:w1",
            origin="BSL",
            dest=dest,
            dep_date=date(2026, 12, 11),
            dep_time=time(18, 30),
            ret_date=date(2026, 12, 14),
            ret_time=time(20),
            nights=3,
            price_eur=Decimal(price),
        )
        db.save_offers(conn, f"kiwi:sweep:near:{dest}", [offer], now)


def stored(conn) -> list[dict]:
    return conn.execute(
        """SELECT watch_id, trip_key, vacation_days, total_eur, shown, out_fare_ids, ret_fare_ids, pattern, kind, band, deal_label, deal_raw,
                  rank_score, expected_eur, bridge, warnings, offer
           FROM trip_cache ORDER BY watch_id, trip_key, vacation_days"""
    ).fetchall()


def quiet(conn, now, **kw) -> Runner:
    """A fetch run without sources: only the results step does anything."""
    return runner(conn, now=now, only=[], **kw)


@pytest.fixture
def fixed_stats(monkeypatch):
    """Usual prices that do not move, so that a partial and a full rebuild rate alike (docs/DECISIONS.md 77)."""
    monkeypatch.setattr(db, "deal_stats", lambda *_a, **_k: Stats())


def test_a_partial_rebuild_stores_exactly_what_a_full_one_stores(conn, fixed_stats, monkeypatch):
    monkeypatch.setattr(runner_module, "MAX_TRIPS", 4)  # World's cap and the others' bind, so `shown` is exercised
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('max_cached_trips', '5')")
    store_world(conn)
    runner(conn).run("recompute")
    later = NOW + timedelta(hours=2)
    db.upsert_fares(
        conn,
        [
            fare("BSL-BCN", "2026-12-11", 33, "@1900"),
            fare("FKB-STN", "2027-01-08", 15, "@1830"),
            fare("SXB-TUN", "2026-12-10", 66, "@1830", "tunisair"),
        ],
        later,
    )
    conn.execute("UPDATE fares SET active = false WHERE origin = 'STN' AND dest = 'DUB' AND dep_date = '2026-12-05'")  # a hub flight gone
    db.save_offers(conn, "kiwi:sweep:near:TIA", [], later)  # a sweep price gone
    result = quiet(conn, later).run()
    assert result.rebuilt == "partial"
    partial = stored(conn)
    assert runner(conn, now=later).run("recompute").rebuilt == "all"
    assert stored(conn) == partial
    assert any(not r["shown"] for r in partial)


def test_a_partial_rebuild_loads_only_the_destinations_that_changed(conn, fixed_stats):
    store_world(conn)
    runner(conn).run("recompute")
    later = NOW + timedelta(hours=1)
    db.upsert_fares(conn, [fare("SXB-OPO", "2026-12-11", 39, "@1900", "volotea")], later)
    result = quiet(conn, later).run()
    legs = result.egress.by_caller["db.load_legs"]
    assert result.rebuilt == "partial" and legs.rows == 6  # SXB-OPO and back, three weekends
    assert result.trips == {
        2: one(conn, "SELECT count(*) FROM trip_cache WHERE watch_id = 2 AND shown"),
        3: one(conn, "SELECT count(*) FROM trip_cache WHERE watch_id = 3 AND shown"),
    }


def test_nothing_changed_nothing_rebuilt_nor_judged(conn):
    store_world(conn)
    conn.execute("UPDATE watches SET alerts_enabled = false")  # no message due from earlier runs
    runner(conn).run("recompute")
    result = quiet(conn, NOW + timedelta(hours=1)).run()
    assert result.rebuilt == "" and "no price changed: trips kept" in result.notes
    assert "db.load_legs" not in result.egress.by_caller and "db.alert_trips" not in result.egress.by_caller


def test_everything_is_rebuilt_once_a_day_and_after_a_watch_changed_but_never_by_a_retry(conn):
    store_world(conn)
    runner(conn).run("recompute")
    tomorrow = NOW + timedelta(days=1)
    db.upsert_fares(conn, [fare("SXB-OPO", "2026-12-11", 39, "@1900", "volotea")], tomorrow)
    assert quiet(conn, tomorrow, retry=True).run().rebuilt == "partial"
    assert quiet(conn, tomorrow).run().rebuilt == "all"
    assert quiet(conn, tomorrow + timedelta(hours=1)).run().rebuilt == ""
    conn.execute("UPDATE watches SET max_price_eur = 150 WHERE mode = 'explore'")
    assert quiet(conn, tomorrow + timedelta(hours=2), retry=True).run().rebuilt == ""
    assert quiet(conn, tomorrow + timedelta(hours=3)).run().rebuilt == "all"


def test_a_retry_never_builds_from_nothing(conn):
    store_world(conn)
    result = quiet(conn, NOW, retry=True).run()
    assert result.rebuilt == "" and result.trips == {} and one(conn, "SELECT count(*) FROM trip_cache") == 0


# --- messages from stored trips ----------------------------------------------------------------------


def test_a_deal_left_for_later_goes_out_with_the_next_run_even_when_nothing_changed(conn):
    db.upsert_fares(
        conn,
        [
            fare("BSL-NBE", "2027-01-14", 30, "day", "google"),
            fare("NBE-BSL", "2027-01-17", 30, "day", "google"),
            fare("SXB-TUN", "2027-02-11", 25, "day", "google"),
            fare("TUN-SXB", "2027-02-14", 25, "day", "google"),
        ],
        NOW,
    )
    texts = []
    for hours in (0, 1, 2, 3):
        telegram = FakeTelegram()
        quiet(conn, NOW + timedelta(hours=hours), telegram=telegram).run()
        texts.append([m["text"] for m in telegram.messages])
    assert [len(t) for t in texts] == [1, 1, 0, 0]
    assert "Total <b>50 €</b>" in texts[0][0] and "Total <b>60 €</b>" in texts[1][0]
    assert "OUTBOUND" in texts[1][0] and "Basel → Enfidha" in texts[1][0]


def test_trips_rebuilt_before_the_detail_pages_are_judged_at_the_end_of_the_run(conn):
    store_world(conn)
    runner(conn).run("recompute")
    db.save_rebuild_state(conn, pending=False)  # nothing left over from before
    db.upsert_fares(conn, [fare("BSL-NBE", "2027-01-14", 20, "@1900", "google"), fare("NBE-BSL", "2027-01-17", 20, "@2000", "google")], NOW)
    telegram = FakeTelegram()
    r = runner(conn, telegram=telegram)
    assert r._results(alert=False)  # as _detail_targets does
    r._results()  # nothing changed since: still judged
    assert len(telegram.messages) == 1 and "Total <b>40 €</b>" in telegram.messages[0]["text"]


def test_the_database_caps_world_exactly_as_prune_does(conn, wctx, monkeypatch):  # noqa: F811
    offers = [
        Offer(
            task_key="",
            origin="BSL",
            dest=dest,
            dep_date=day,
            dep_time=time(18),
            ret_date=day + timedelta(days=7),
            ret_time=time(20),
            nights=7,
            price_eur=Decimal(price),
        )
        for dest, price in (("BKK", 600), ("JFK", 450), ("DXB", 300))
        for day in (date(2027, 3, 1), date(2027, 3, 8), date(2027, 4, 5))
    ]
    trips = build_world(world(), [], [], offers, wctx, engine(), cap=False)
    monkeypatch.setattr(world_module, "MAX_TRIPS", 5)
    expected = {t.key for t in prune(trips)}
    db.save_trips(conn, world(), trips, NOW, limit=5)
    assert {r["trip_key"] for r in conn.execute("SELECT trip_key FROM trip_cache WHERE watch_id = 3 AND shown")} == expected
    assert len(expected) == 5 and len(trips) == 9


# --- the guard ---------------------------------------------------------------------------------------


def fill_month(conn, per_day: int) -> None:
    """November up to yesterday (NOW is 30 November)."""
    for day in range(1, 30):
        db.add_egress(conn, datetime(2026, 11, day, 12, tzinfo=UTC), per_day, 1)


def test_near_the_limit_only_tunisia_is_fetched_and_one_message_says_so(conn, monkeypatch):
    fill_month(conn, 145_000_000)  # 4.2 GB used, about 4.3 projected: 86 %
    done: list = []
    monkeypatch.setattr(Runner, "execute", lambda self, source, task: done.append(task) or (0, 0))
    telegram = FakeTelegram()
    result = runner(conn, telegram=telegram, only=["kiwi", "google", "tunisair"]).run()
    assert any("Tunisia only: transfer estimate 8" in n for n in result.notes)
    assert done and all(t.priority in TUNISIA_TASKS for t in done) and {t.kind for t in done} >= {"kiwi_tunisia"}
    assert len(telegram.messages) == 1 and "Neon transfer" in telegram.messages[0]["text"]
    assert all(w == 1 for w in result.trips)  # only the Tunisia watch was rebuilt
    assert one(conn, "SELECT inputs FROM trip_rebuild").endswith("~")  # the others follow with the next normal run


def test_just_below_the_limit_runs_are_skipped(conn):
    fill_month(conn, 165_000_000)  # 4.8 GB used: 97 %
    result = runner(conn, telegram=FakeTelegram()).run()
    assert result.stats == {} and "skipped: transfer estimate" in result.notes[0]
    assert one(conn, "SELECT status FROM runs WHERE source = 'total' ORDER BY id DESC LIMIT 1") == "skipped"
    assert runner(conn).run("recompute").rebuilt == "all"  # asked for by hand
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('egress_guard', 'false')")
    assert "skipped" not in " ".join(runner(conn, only=[]).run().notes)
