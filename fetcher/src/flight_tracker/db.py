"""All SQL of the fetcher. Every function takes an explicit `now`, so tests can move the clock."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .config import REPO_ROOT, AppConfig
from .models import AirportInfo, Fare, OriginTimes, Route, Station, Watch
from .trips import Leg, Trip

Conn = psycopg.Connection[dict[str, Any]]
MIGRATIONS = REPO_ROOT / "db" / "migrations"
SEEDS = REPO_ROOT / "db" / "seed"


def connect(url: str) -> Conn:
    if not url:
        raise SystemExit("DATABASE_URL is not set (see fetcher/.env.example)")
    # prepare_threshold=None keeps Neon's pooled (PgBouncer) connection string working.
    conn = psycopg.connect(url, row_factory=dict_row, autocommit=True, prepare_threshold=None, connect_timeout=30)
    conn.execute("SET TIME ZONE 'UTC'")
    return conn


# --- migrations --------------------------------------------------------------------------------------


def migrate(conn: Conn, seed: bool = True) -> list[str]:
    """Applies new files of db/migrations once, then the idempotent seeds."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name in done:
            continue
        with conn.transaction():
            conn.execute(_sql(path))
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
        applied.append(path.name)
    if seed:
        for path in sorted(SEEDS.glob("*.sql")):
            with conn.transaction():
                conn.execute(_sql(path))
            applied.append(f"seed/{path.name}")
    return applied


def _sql(path: Path) -> bytes:
    return path.read_bytes()


# --- configuration -----------------------------------------------------------------------------------


def load_config(conn: Conn) -> AppConfig:
    return AppConfig.from_rows({r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM app_settings")})


def load_airports(conn: Conn) -> dict[str, AirportInfo]:
    rows = conn.execute("SELECT iata, city, country, country_code, lat, lon, tz FROM airports")
    return {r["iata"]: AirportInfo(**r) for r in rows}


def load_origin_times(conn: Conn) -> dict[str, OriginTimes]:
    rows = conn.execute("SELECT iata, after_work_dep, half_day_dep FROM origin_settings")
    return {r["iata"]: OriginTimes(after_work=r["after_work_dep"], half_day=r["half_day_dep"]) for r in rows}


def load_watches(conn: Conn) -> list[Watch]:
    rows = conn.execute(
        """SELECT w.* FROM watches w JOIN users u ON u.id = w.owner
           WHERE w.active AND u.active ORDER BY w.id"""
    )
    return [Watch(**r) for r in rows]


def load_users(conn: Conn) -> dict[int, dict[str, Any]]:
    return {r["id"]: r for r in conn.execute("SELECT id, name, telegram_chat_id, is_owner FROM users WHERE active")}


def load_fx(conn: Conn) -> tuple[dict[str, Decimal], datetime | None]:
    rows = conn.execute("SELECT currency, per_eur, updated_at FROM fx_rates").fetchall()
    return {r["currency"]: r["per_eur"] for r in rows}, min((r["updated_at"] for r in rows), default=None)


def save_fx(conn: Conn, rates: dict[str, Decimal], now: datetime) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO fx_rates (currency, per_eur, updated_at) VALUES (%s, %s, %s)
               ON CONFLICT (currency) DO UPDATE SET per_eur = EXCLUDED.per_eur, updated_at = EXCLUDED.updated_at""",
            [(c, r, now) for c, r in rates.items()],
        )


# --- routes ------------------------------------------------------------------------------------------


def load_routes(conn: Conn) -> list[Route]:
    rows = conn.execute("SELECT origin, dest, source, carrier, scope, status, weekdays FROM routes WHERE status <> 'inactive'")
    return [Route(**r) for r in rows]


def save_discovery(conn: Conn, source: str, origin: str, routes: Sequence[Route], stations: Sequence[Station], now: datetime) -> None:
    """Upserts both directions; routes the source no longer lists become inactive."""
    if not routes:
        return
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO airports (iata, name, city, country, country_code, lat, lon, tz)
               VALUES (%s, %s, %s, %s, %s, %s, %s, 'Europe/Berlin') ON CONFLICT (iata) DO NOTHING""",
            [(s.iata, s.name, s.city, s.country, s.country_code[:2], s.lat, s.lon) for s in stations],
        )
        cur.executemany(
            """INSERT INTO routes (origin, dest, source, carrier, scope, status, first_seen, last_seen)
               VALUES (%s, %s, %s, %s, 'explore', 'active', %s, %s)
               ON CONFLICT (origin, dest, source) DO UPDATE SET
                   status = 'active', last_seen = EXCLUDED.last_seen, carrier = EXCLUDED.carrier""",
            [(a, b, source, r.carrier, now, now) for r in routes for a, b in ((r.origin, r.dest), (r.dest, r.origin))],
        )
        cur.execute(
            """UPDATE routes SET status = 'inactive'
               WHERE source = %s AND (origin = %s OR dest = %s) AND scope = 'explore' AND last_seen < %s""",
            (source, origin, origin, now),
        )


def refresh_routes_from_fares(conn: Conn, now: datetime) -> None:
    """Learns operating weekdays, promotes candidates with a direct fare, demotes routes silent for 45 days."""
    conn.execute(
        """UPDATE routes r SET weekdays = f.days, last_seen = f.seen,
                  status = CASE WHEN r.status = 'candidate' THEN 'active' ELSE r.status END
           FROM (SELECT origin, dest, source, array_agg(DISTINCT extract(isodow FROM dep_date)::int) AS days,
                        max(last_seen) AS seen
                 FROM fares WHERE active AND stops = 0 AND dep_date >= %s::date GROUP BY 1, 2, 3) f
           WHERE (r.origin, r.dest, r.source) = (f.origin, f.dest, f.source)
             AND (r.weekdays IS DISTINCT FROM f.days OR r.last_seen IS DISTINCT FROM f.seen OR r.status = 'candidate')""",
        (now,),
    )
    conn.execute(
        """UPDATE routes SET status = 'candidate'
           WHERE source = 'google' AND status = 'active' AND last_seen < %s::timestamptz - interval '45 days'""",
        (now,),
    )


# --- fares -------------------------------------------------------------------------------------------

_FARE_COLUMNS = (
    "origin", "dest", "dep_date", "dep_time", "dep_not_before", "arr_date", "arr_time", "arr_estimated", "carrier",
    "flight_no", "stops", "via", "price_eur", "price_orig", "currency_orig", "bag_label", "source", "slot",
    "booking_url", "only_flight",
)  # fmt: skip

# Flight details learned from a result page survive a later calendar refresh only while they are
# certain: same price as when confirmed, or the only flight of that day.
_UPSERT = """
WITH old AS (
    SELECT f.id, f.price_eur FROM fares f JOIN fare_staging s USING (source, origin, dest, dep_date, slot)
), up AS (
    INSERT INTO fares AS f (origin, dest, dep_date, dep_time, dep_not_before, arr_date, arr_time, arr_estimated,
        carrier, flight_no, stops, via, price_eur, price_orig, currency_orig, bag_label, source, slot,
        booking_url, only_flight, details_price, first_seen, last_seen)
    SELECT origin, dest, dep_date, dep_time, dep_not_before, arr_date, arr_time, arr_estimated,
        carrier, flight_no, stops, via, price_eur, price_orig, currency_orig, bag_label, source, slot,
        booking_url, only_flight, CASE WHEN dep_time IS NOT NULL THEN price_eur END, %(now)s, %(now)s
    FROM fare_staging
    ON CONFLICT (source, origin, dest, dep_date, slot) DO UPDATE SET
        (dep_time, arr_date, arr_time, arr_estimated, carrier, flight_no, bag_label, only_flight, details_price) = (
            SELECT CASE WHEN k THEN f.dep_time ELSE EXCLUDED.dep_time END,
                   CASE WHEN k THEN f.arr_date ELSE EXCLUDED.arr_date END,
                   CASE WHEN k THEN f.arr_time ELSE EXCLUDED.arr_time END,
                   CASE WHEN k THEN f.arr_estimated ELSE EXCLUDED.arr_estimated END,
                   CASE WHEN k THEN f.carrier ELSE EXCLUDED.carrier END,
                   CASE WHEN k OR EXCLUDED.flight_no = '' AND EXCLUDED.dep_time = f.dep_time
                        THEN f.flight_no ELSE EXCLUDED.flight_no END,
                   CASE WHEN k THEN f.bag_label ELSE EXCLUDED.bag_label END,
                   CASE WHEN k THEN f.only_flight ELSE EXCLUDED.only_flight END,
                   CASE WHEN k THEN f.details_price ELSE EXCLUDED.details_price END
            FROM (SELECT EXCLUDED.dep_time IS NULL AND f.dep_time IS NOT NULL
                         AND (f.only_flight OR f.details_price = EXCLUDED.price_eur) AS k) t),
        stops = EXCLUDED.stops, via = EXCLUDED.via,
        price_eur = EXCLUDED.price_eur, price_orig = EXCLUDED.price_orig, currency_orig = EXCLUDED.currency_orig,
        dep_not_before = EXCLUDED.dep_not_before, booking_url = EXCLUDED.booking_url,
        last_seen = EXCLUDED.last_seen, active = true
    RETURNING f.id, f.price_eur
), hist AS (
    INSERT INTO fare_history (fare_id, price_eur, seen_at)
    SELECT up.id, up.price_eur, %(now)s FROM up LEFT JOIN old ON old.id = up.id
    WHERE old.id IS NULL OR old.price_eur <> up.price_eur
    ON CONFLICT (fare_id, seen_at) DO UPDATE SET price_eur = EXCLUDED.price_eur
    RETURNING 1
)
SELECT (SELECT count(*) FROM up) AS seen, (SELECT count(*) FROM hist) AS changed
"""


def upsert_fares(conn: Conn, fares: Iterable[Fare], now: datetime) -> tuple[int, int]:
    """Returns (seen, changed). History gets a row only when a price is new or different."""
    unique: dict[tuple, Fare] = {}
    for fare in fares:
        key = (fare.source, fare.origin, fare.dest, fare.dep_date, fare.slot)
        if key not in unique or fare.price_eur < unique[key].price_eur:
            unique[key] = fare
    if not unique:
        return 0, 0
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"CREATE TEMP TABLE fare_staging ON COMMIT DROP AS SELECT {', '.join(_FARE_COLUMNS)} FROM fares LIMIT 0")
        with cur.copy(f"COPY fare_staging ({', '.join(_FARE_COLUMNS)}) FROM STDIN") as copy:
            for fare in unique.values():
                copy.write_row([getattr(fare, c) for c in _FARE_COLUMNS])
        row = cur.execute(_UPSERT, {"now": now}).fetchone()
        assert row is not None
        return row["seen"], row["changed"]


def retire_missing(
    conn: Conn, source: str, origin: str, dest: str, date_from: date, date_to: date, fares: Sequence[Fare], slot: str | None = None
) -> int:
    """After a complete day-by-day answer: fares it contradicts are no longer bookable.

    A date that is gone retires its rows; a row cheaper than the reported cheapest is outdated.
    With `slot`, only rows of that departure-time slot are judged.
    """
    cheapest: dict[date, Decimal] = {}
    for f in fares:
        cheapest[f.dep_date] = min(f.price_eur, cheapest.get(f.dep_date, f.price_eur))
    dates, prices = list(cheapest), list(cheapest.values())
    cur = conn.execute(
        """UPDATE fares f SET active = false
           WHERE source = %s AND origin = %s AND dest = %s AND dep_date BETWEEN %s AND %s AND active AND stops = 0
             AND (%s::text IS NULL OR slot = %s)
             AND NOT EXISTS (SELECT 1 FROM unnest(%s::date[], %s::numeric[]) AS t(d, p)
                             WHERE t.d = f.dep_date AND f.price_eur >= t.p)""",
        (source, origin, dest, date_from, date_to, slot, slot, dates, prices),
    )
    return cur.rowcount


def retire_day(conn: Conn, source: str, origin: str, day: date, not_before: Any, fares: Sequence[Fare]) -> int:
    """Same idea for an answer that lists every destination of one origin on one day."""
    cheapest: dict[str, Decimal] = {}
    for f in fares:
        cheapest[f.dest] = min(f.price_eur, cheapest.get(f.dest, f.price_eur))
    cur = conn.execute(
        """UPDATE fares f SET active = false
           WHERE source = %s AND origin = %s AND dep_date = %s AND active
             AND (%s::time IS NULL OR dep_time >= %s::time)
             AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[], %s::numeric[]) AS t(d, p)
                             WHERE t.d = f.dest AND f.price_eur >= t.p)""",
        (source, origin, day, not_before, not_before, list(cheapest), list(cheapest.values())),
    )
    return cur.rowcount


def retire_cheaper(conn: Conn, fares: Sequence[Fare]) -> int:
    """For answers that only prove a lower bound (round-trip search): drop rows below it on that date."""
    count = 0
    for f in fares:
        count += conn.execute(
            """UPDATE fares SET active = false WHERE source = %s AND origin = %s AND dest = %s AND dep_date = %s
               AND active AND price_eur < %s""",
            (f.source, f.origin, f.dest, f.dep_date, f.price_eur),
        ).rowcount
    return count


def load_legs(conn: Conn, config: AppConfig, now: datetime) -> list[Leg]:
    """Bookable legs: active and refreshed recently enough for their tier."""
    s1, s2, s3 = config.stale_days
    rows = conn.execute(
        """SELECT id, origin, dest, dep_date, price_eur, dep_time, dep_not_before, arr_date, arr_time, carrier, stops, source
           FROM fares
           WHERE active AND dep_date >= %(now)s::date
             AND last_seen > %(now)s::timestamptz - make_interval(days => CASE
                   WHEN dep_date <= %(now)s::date + %(t1)s THEN %(s1)s
                   WHEN dep_date <= %(now)s::date + %(t2)s THEN %(s2)s ELSE %(s3)s END)""",
        {"now": now, "t1": config.tier1_days, "t2": config.tier2_days, "s1": s1, "s2": s2, "s3": s3},
    )
    return [
        Leg(
            id=r["id"], origin=r["origin"], dest=r["dest"], dep_date=r["dep_date"], price=r["price_eur"],
            dep_time=r["dep_time"], dep_not_before=r["dep_not_before"], arr_date=r["arr_date"], arr_time=r["arr_time"],
            carrier=r["carrier"], stops=r["stops"], source=r["source"],
        )
        for r in rows
    ]  # fmt: skip


def cheapest_by_route(conn: Conn, today: date) -> dict[tuple[str, str], Decimal]:
    rows = conn.execute("SELECT origin, dest, min(price_eur) AS p FROM fares WHERE active AND dep_date >= %s GROUP BY 1, 2", (today,))
    return {(r["origin"], r["dest"]): r["p"] for r in rows}


def fares_by_id(conn: Conn, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM fares WHERE id = ANY(%s)", (list(set(ids)),))
    return {r["id"]: r for r in rows}


def histories(conn: Conn, ids: Iterable[int]) -> dict[int, list[tuple[datetime, Decimal]]]:
    out: dict[int, list[tuple[datetime, Decimal]]] = {}
    for r in conn.execute("SELECT fare_id, seen_at, price_eur FROM fare_history WHERE fare_id = ANY(%s) ORDER BY seen_at", (list(set(ids)),)):
        out.setdefault(r["fare_id"], []).append((r["seen_at"], r["price_eur"]))
    return out


def snapshot_medians(conn: Conn, now: datetime) -> None:
    """Today's median price per route and departure month."""
    conn.execute(
        """INSERT INTO route_month_daily (origin, dest, dep_month, day, median_price, n)
           SELECT origin, dest, date_trunc('month', dep_date)::date, %(now)s::date,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY price_eur), count(*)
           FROM fares WHERE active AND stops = 0 AND dep_date >= %(now)s::date
                        AND last_seen > %(now)s::timestamptz - interval '14 days'
           GROUP BY 1, 2, 3
           ON CONFLICT (origin, dest, dep_month, day) DO UPDATE SET median_price = EXCLUDED.median_price, n = EXCLUDED.n""",
        {"now": now},
    )


def load_baselines(conn: Conn, now: datetime) -> dict[tuple[str, str, date], tuple[Decimal, int]]:
    """30-day median per route and month, with the number of days behind it (today excluded)."""
    rows = conn.execute(
        """SELECT origin, dest, dep_month, percentile_cont(0.5) WITHIN GROUP (ORDER BY median_price) AS med, count(*) AS days
           FROM route_month_daily WHERE day < %(now)s::date AND day >= %(now)s::date - 30 GROUP BY 1, 2, 3""",
        {"now": now},
    )
    return {(r["origin"], r["dest"], r["dep_month"]): (Decimal(str(r["med"])), r["days"]) for r in rows}


# --- trips and alerts --------------------------------------------------------------------------------


def save_trips(conn: Conn, watch_id: int, trips: Sequence[Trip], now: datetime) -> None:
    columns = (
        "watch_id, trip_key, vacation_days, vacation_estimated, origin, dest_in, dest_out, return_to, out_date, ret_date, "
        "nights, pattern, total_eur, max_allowed_eur, open_jaw, self_transfer, stops, out_fare_ids, ret_fare_ids, warnings, computed_at"
    )
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM trip_cache WHERE watch_id = %s", (watch_id,))
        with cur.copy(f"COPY trip_cache ({columns}) FROM STDIN") as copy:
            for t in trips:
                copy.write_row(
                    (
                        watch_id, t.key, t.vacation.days, t.vacation.estimated, t.out.origin, t.out.dest, t.ret.origin,
                        t.ret.dest, t.out_date, t.ret_date, t.nights, t.pattern, t.total, t.limit, t.open_jaw,
                        t.self_transfer, t.stops, [x.id for x in t.out.legs], [x.id for x in t.ret.legs],
                        list(t.warnings), now,
                    )
                )  # fmt: skip


def lowest_alerted(conn: Conn, watch_id: int) -> dict[str, Decimal]:
    rows = conn.execute("SELECT trip_key, min(price_eur) AS p FROM alerts_sent WHERE watch_id = %s GROUP BY 1", (watch_id,))
    return {r["trip_key"]: r["p"] for r in rows}


def record_alerts(conn: Conn, rows: Iterable[tuple[int, str, str, Decimal, str]], now: datetime) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO alerts_sent (watch_id, trip_key, reason, price_eur, delivery, sent_at) VALUES (%s, %s, %s, %s, %s, %s)",
            [(*r, now) for r in rows],
        )


# --- scheduling, runs, health ------------------------------------------------------------------------


def load_fetch_state(conn: Conn) -> dict[str, dict[str, Any]]:
    return {r["task_key"]: r for r in conn.execute("SELECT task_key, last_ok_at, last_try_at, fails, last_count FROM fetch_state")}


def save_fetch_state(conn: Conn, key: str, now: datetime, ok: bool, count: int = 0) -> None:
    conn.execute(
        """INSERT INTO fetch_state (task_key, last_ok_at, last_try_at, fails, last_count)
           VALUES (%(k)s, CASE WHEN %(ok)s THEN %(now)s::timestamptz END, %(now)s, CASE WHEN %(ok)s THEN 0 ELSE 1 END, %(n)s)
           ON CONFLICT (task_key) DO UPDATE SET
               last_ok_at = COALESCE(EXCLUDED.last_ok_at, fetch_state.last_ok_at), last_try_at = EXCLUDED.last_try_at,
               fails = CASE WHEN %(ok)s THEN 0 ELSE fetch_state.fails + 1 END,
               last_count = CASE WHEN %(ok)s THEN %(n)s ELSE fetch_state.last_count END""",
        {"k": key, "ok": ok, "now": now, "n": count},
    )


def start_run(conn: Conn, group: UUID, kind: str, trigger: str, source: str, now: datetime) -> int:
    row = conn.execute(
        "INSERT INTO runs (run_group, kind, trigger, source, started_at) VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (group, kind, trigger, source, now),
    ).fetchone()
    assert row is not None
    return row["id"]


def finish_run(conn: Conn, run_id: int, status: str, seconds: float, **fields: Any) -> None:
    allowed = ("requests", "errors", "tasks_done", "tasks_due", "fares_seen", "fares_changed", "alerts", "notes")
    sets = ", ".join(f"{k} = %({k})s" for k in fields if k in allowed)
    conn.execute(
        f"""UPDATE runs SET status = %(status)s, finished_at = started_at + make_interval(secs => %(secs)s)
            {", " + sets if sets else ""} WHERE id = %(id)s""",
        {"status": status, "secs": seconds, "id": run_id, **fields},
    )


def update_source_health(conn: Conn, source: str, ok: bool, error: str, now: datetime, threshold: int) -> str | None:
    """Returns 'down' or 'recovered' when the owner should hear about it."""
    row = conn.execute(
        """INSERT INTO source_health (source, fail_streak, last_ok_at, last_error)
           VALUES (%(s)s, CASE WHEN %(ok)s THEN 0 ELSE 1 END, CASE WHEN %(ok)s THEN %(now)s::timestamptz END, %(e)s)
           ON CONFLICT (source) DO UPDATE SET
               fail_streak = CASE WHEN %(ok)s THEN 0 ELSE source_health.fail_streak + 1 END,
               last_ok_at = COALESCE(EXCLUDED.last_ok_at, source_health.last_ok_at),
               last_error = CASE WHEN %(ok)s THEN source_health.last_error ELSE %(e)s END
           RETURNING fail_streak, alerted""",
        {"s": source, "ok": ok, "now": now, "e": error[:400]},
    ).fetchone()
    assert row is not None
    if not ok and row["fail_streak"] >= threshold and not row["alerted"]:
        return "down"
    if ok and row["alerted"]:
        return "recovered"
    return None


def set_health_alerted(conn: Conn, source: str, alerted: bool) -> None:
    conn.execute("UPDATE source_health SET alerted = %s WHERE source = %s", (alerted, source))


def db_size_mb(conn: Conn) -> float:
    row = conn.execute("SELECT pg_database_size(current_database()) / 1048576.0 AS mb").fetchone()
    assert row is not None
    return float(row["mb"])


def as_json(value: Any) -> str:
    return json.dumps(value, default=str)
