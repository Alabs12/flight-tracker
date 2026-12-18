"""All SQL of the fetcher. Every function takes an explicit `now`, so tests can move the clock."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .config import REPO_ROOT, AppConfig
from .deals import TUNISIA, Deal, Prior, Sample, Stats
from .egress import Meter, MeteredConnection, MeteredCursor
from .models import AirportInfo, Fare, Offer, OriginTimes, Route, Station, Watch
from .redact import redact
from .sources.kiwi import booking_url
from .trips import Journey, Leg, Trip
from .vacation import VacationCost

Conn = psycopg.Connection[dict[str, Any]]
MIGRATIONS = REPO_ROOT / "db" / "migrations"
SEEDS = REPO_ROOT / "db" / "seed"


class DatabaseUnavailable(Exception):
    """No connection. The text is safe for public logs."""


def direct_url(url: str) -> str:
    """Neon's pooled address shares server sessions between clients, which breaks session advisory locks.
    A fetch run is one long connection, so it uses the direct address (same host without `-pooler`)."""
    parts = urlsplit(url)
    if "-pooler." not in (parts.hostname or ""):
        return url
    return urlunsplit(parts._replace(netloc=parts.netloc.replace("-pooler.", ".", 1)))


def meter_of(conn: Conn) -> Meter:
    """The connection's meter; a connection not made by `connect` gets a fresh one that nothing fills."""
    return getattr(conn, "meter", None) or Meter()


def connect(url: str) -> Conn:
    if not url:
        raise SystemExit("DATABASE_URL is not set (see fetcher/.env.example)")
    try:
        conn = MeteredConnection.connect(
            direct_url(url), row_factory=dict_row, cursor_factory=MeteredCursor, autocommit=True, prepare_threshold=None, connect_timeout=30,
            keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
        )  # fmt: skip
        conn.meter = Meter()  # every result is counted (egress.py)
        conn.execute("SET TIME ZONE 'UTC'")
    except psycopg.OperationalError as exc:
        raise DatabaseUnavailable(f"no database connection: {redact(str(exc))[:200]}") from None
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
    rows = conn.execute("SELECT iata, city, country_code, lat, lon, tz, metro FROM airports")
    return {r["iata"]: AirportInfo(**r) for r in rows}


def visited_of(conn: Conn, owner: int) -> set[str]:
    """Metro keys (models.metro_key) this person has been to."""
    return {r["metro"] for r in conn.execute("SELECT metro FROM visited WHERE owner = %s", (owner,))}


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


def deactivate_route(conn: Conn, source: str, origin: str, dest: str) -> None:
    """Both directions, with their fares. The weekly discovery brings the route back if the source lists it again."""
    both = {"s": source, "a": origin, "b": dest}
    where = "source = %(s)s AND (origin, dest) IN ((%(a)s, %(b)s), (%(b)s, %(a)s))"
    with conn.transaction():
        conn.execute(f"UPDATE routes SET status = 'inactive' WHERE {where}", both)
        conn.execute(f"UPDATE fares SET active = false WHERE {where} AND active", both)


def refresh_routes_from_fares(conn: Conn, now: datetime) -> None:
    """Learns operating weekdays, promotes candidates with a direct fare, demotes routes silent for 45 days."""
    conn.execute(
        """UPDATE routes r SET weekdays = f.days, last_seen = f.seen,
                  status = CASE WHEN r.status = 'candidate' THEN 'active' ELSE r.status END
           FROM (SELECT origin, dest, source, array_agg(DISTINCT extract(isodow FROM dep_date)::int) AS days,
                        max(last_seen) AS seen
                 FROM fares WHERE active AND bundle IS NULL AND stops = 0 AND dep_date >= %s::date GROUP BY 1, 2, 3) f
           WHERE (r.origin, r.dest, r.source) = (f.origin, f.dest, f.source)
             AND (r.weekdays IS DISTINCT FROM f.days OR r.last_seen IS DISTINCT FROM f.seen OR r.status = 'candidate')""",
        (now,),
    )
    conn.execute(
        """UPDATE routes SET status = 'candidate'
           WHERE source = 'google' AND status = 'active' AND last_seen < %s::timestamptz - interval '45 days'""",
        (now,),
    )


# --- locks: one fetcher per source, one trips/alerts step at a time ----------------------------------


def try_lock(conn: Conn, name: str) -> bool:
    """Session lock: released by `unlock`, or by the server as soon as the connection is gone."""
    row = conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS ok", (f"flight-tracker:{name}",)).fetchone()
    assert row is not None
    return row["ok"]


def wait_lock(conn: Conn, name: str, seconds: int) -> bool:
    try:
        with conn.transaction():
            conn.execute(f"SET LOCAL lock_timeout = '{int(seconds)}s'")
            conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (f"flight-tracker:{name}",))
    except psycopg.errors.LockNotAvailable:
        return False
    return True


def unlock(conn: Conn, name: str) -> None:
    conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (f"flight-tracker:{name}",))


# --- task leases -------------------------------------------------------------------------------------


def lease_tasks(conn: Conn, tasks: Sequence[tuple[str, datetime | None]], owner: str, now: datetime, minutes: int) -> set[str]:
    """Takes the given tasks for `owner`; returns the keys it got.

    `tasks` holds (key, last_ok_at at planning time): a task somebody finished since then is not due
    any more and is left out, as is one under a valid lease. SKIP LOCKED keeps two concurrent callers
    from waiting for each other.
    """
    keys, known = [k for k, _ in tasks], [t for _, t in tasks]
    with conn.transaction():
        conn.execute("INSERT INTO fetch_state (task_key) SELECT unnest(%s::text[]) ON CONFLICT DO NOTHING", (sorted(keys),))
        rows = conn.execute(
            """WITH free AS (
                   SELECT s.task_key FROM fetch_state s
                   JOIN unnest(%(keys)s::text[], %(known)s::timestamptz[]) AS t(key, ok) ON t.key = s.task_key
                   WHERE (s.lease_until IS NULL OR s.lease_until <= %(now)s) AND s.last_ok_at IS NOT DISTINCT FROM t.ok
                   FOR UPDATE OF s SKIP LOCKED
               )
               UPDATE fetch_state s SET lease_owner = %(owner)s, lease_until = %(now)s::timestamptz + make_interval(mins => %(min)s)
               FROM free WHERE s.task_key = free.task_key RETURNING s.task_key""",
            {"keys": keys, "known": known, "now": now, "owner": owner, "min": minutes},
        ).fetchall()
    return {r["task_key"] for r in rows}


def release_leases(conn: Conn, owner: str) -> None:
    conn.execute("UPDATE fetch_state SET lease_owner = NULL, lease_until = NULL WHERE lease_owner = %s", (owner,))


# --- workers and Neon --------------------------------------------------------------------------------


def heartbeat(conn: Conn, name: str, kind: str, sources: Sequence[str], interval_min: int | None, now: datetime, status: str | None = None) -> None:
    """Written at the start and the end of a run only, so that the database can sleep in between."""
    conn.execute(
        """INSERT INTO workers (name, kind, sources, interval_min, last_seen, last_run, last_status)
           VALUES (%(n)s, %(k)s, %(s)s, %(i)s, %(now)s, CASE WHEN %(st)s::text IS NOT NULL THEN %(now)s::timestamptz END, COALESCE(%(st)s, ''))
           ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind, sources = EXCLUDED.sources, interval_min = EXCLUDED.interval_min,
               last_seen = EXCLUDED.last_seen, last_run = COALESCE(EXCLUDED.last_run, workers.last_run),
               last_status = COALESCE(%(st)s, workers.last_status)""",
        {"n": name, "k": kind, "s": list(sources), "i": interval_min, "now": now, "st": status},
    )


def neon_estimate(conn: Conn, config: AppConfig, now: datetime) -> tuple[float, float]:
    """(used, projected) CU-hours of this month; see db/migrations/002."""
    row = conn.execute(
        "SELECT used, projected FROM neon_estimate(%s, %s::numeric, %s, %s::numeric)",
        (now, config.neon_compute_cu, config.neon_idle_minutes, config.neon_other_hours_day),
    ).fetchone()
    assert row is not None
    return float(row["used"] or 0), float(row["projected"] or 0)


# --- fares -------------------------------------------------------------------------------------------

_FARE_COLUMNS = (
    "origin", "dest", "dep_date", "dep_time", "dep_not_before", "arr_date", "arr_time", "arr_estimated", "carrier",
    "flight_no", "stops", "via", "separate_tickets", "price_eur", "price_orig", "currency_orig", "bag_label", "source", "slot",
    "booking_url", "only_flight", "bundle", "duration_min", "overnight_layover",
)  # fmt: skip

# Flight details learned from a result page survive a later calendar refresh only while they are
# certain: same price as when confirmed, or the only flight of that day.
_UPSERT = """
WITH old AS (
    SELECT f.id, f.price_eur FROM fares f JOIN fare_staging s USING (source, origin, dest, dep_date, slot)
), up AS (
    INSERT INTO fares AS f (origin, dest, dep_date, dep_time, dep_not_before, arr_date, arr_time, arr_estimated,
        carrier, flight_no, stops, via, separate_tickets, price_eur, price_orig, currency_orig, bag_label, source, slot,
        booking_url, only_flight, bundle, duration_min, overnight_layover, details_price, first_seen, last_seen)
    SELECT origin, dest, dep_date, dep_time, dep_not_before, arr_date, arr_time, arr_estimated,
        carrier, flight_no, stops, via, separate_tickets, price_eur, price_orig, currency_orig, bag_label, source, slot,
        booking_url, only_flight, bundle, duration_min, overnight_layover, CASE WHEN dep_time IS NOT NULL THEN price_eur END, %(now)s, %(now)s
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
        stops = EXCLUDED.stops, via = EXCLUDED.via, separate_tickets = EXCLUDED.separate_tickets,
        price_eur = EXCLUDED.price_eur, price_orig = EXCLUDED.price_orig, currency_orig = EXCLUDED.currency_orig,
        dep_not_before = EXCLUDED.dep_not_before, booking_url = EXCLUDED.booking_url,
        duration_min = COALESCE(EXCLUDED.duration_min, f.duration_min), overnight_layover = EXCLUDED.overnight_layover,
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


def retire_search(
    conn: Conn,
    source: str,
    origins: Sequence[str],
    dests: Sequence[str] | None,
    date_from: date,
    date_to: date,
    fares: Sequence[Fare],
    *,
    not_before: Any = None,
    max_stops: int = 0,
    max_price: Decimal | None = None,
) -> int:
    """After a complete answer to a many-to-many search: rows it would have had to contain, or that are cheaper
    than the cheapest it reported for their route and day, are no longer bookable."""
    cheapest: dict[tuple[str, str, date], Decimal] = {}
    for f in fares:
        key = (f.origin, f.dest, f.dep_date)
        cheapest[key] = min(f.price_eur, cheapest.get(key, f.price_eur))
    o, d, day = ([k[i] for k in cheapest] for i in range(3))
    cur = conn.execute(
        """UPDATE fares f SET active = false
           WHERE source = %(src)s AND active AND bundle IS NULL AND origin = ANY(%(o)s) AND (%(d)s::text[] IS NULL OR dest = ANY(%(d)s))
             AND dep_date BETWEEN %(a)s AND %(b)s AND stops <= %(stops)s
             AND (%(nb)s::time IS NULL OR dep_time >= %(nb)s::time) AND (%(max)s::numeric IS NULL OR price_eur <= %(max)s)
             AND NOT EXISTS (SELECT 1 FROM unnest(%(ko)s::text[], %(kd)s::text[], %(kt)s::date[], %(kp)s::numeric[]) AS t(o, d, day, p)
                             WHERE (t.o, t.d, t.day) = (f.origin, f.dest, f.dep_date) AND f.price_eur >= t.p)""",
        {
            "src": source, "o": list(origins), "d": list(dests) if dests is not None else None, "a": date_from, "b": date_to,
            "stops": max_stops, "nb": not_before, "max": max_price, "ko": o, "kd": d, "kt": day, "kp": list(cheapest.values()),
        },
    )  # fmt: skip
    return cur.rowcount


def merge_fares(conn: Conn, now: datetime) -> int:
    """Same flight number (or airline and minute) + date = one fare, across sources."""
    row = conn.execute("SELECT merge_fares(%s::date) AS n", (now,)).fetchone()
    assert row is not None
    return row["n"]


# --- trip inputs, staged on the server --------------------------------------------------------------
#
# A rebuild first copies what trips are built from into temporary tables of its own session (nothing travels), then
# compares their hashes with `trip_inputs`, the inputs of the last rebuild. Only the routes that differ come back,
# and only the legs of the destinations they touch are loaded (docs/DECISIONS.md 77).

_LEG_COLUMNS = (
    "id, origin, dest, dep_date, price_eur, dep_time, dep_not_before, stops, separate_tickets, duration_min, overnight_layover, arr_date, arr_time"
)
_MESSAGE_COLUMNS = _LEG_COLUMNS + ", carrier, source"  # what a message shows besides


def stage_inputs(conn: Conn, config: AppConfig, now: datetime) -> None:
    """legs_now: bookable legs, active and refreshed recently enough for their tier, one per flight (the cheapest source's
    row, with the exact arrival if any source knows it). bundles_now: return tickets refreshed within the first tier.
    offers_now: the cheapest few sweep prices per destination, sweep band and month."""
    s1, s2, s3 = config.stale_days
    args = {"now": now, "t1": config.tier1_days, "t2": config.tier2_days, "s1": s1, "s2": s2, "s3": s3}
    conn.execute("DROP TABLE IF EXISTS legs_now, bundles_now, offers_now, inputs_now")
    conn.execute(
        """CREATE TEMP TABLE legs_now AS
           WITH fresh AS (
               SELECT id, COALESCE(group_id, id) AS g, origin, dest, dep_date, price_eur, dep_time, dep_not_before, arr_date, arr_time,
                      arr_estimated, carrier, stops, source, separate_tickets, duration_min, overnight_layover
               FROM fares
               WHERE active AND bundle IS NULL AND dep_date >= %(now)s::date
                 AND last_seen > %(now)s::timestamptz - make_interval(days => CASE
                       WHEN dep_date <= %(now)s::date + %(t1)s THEN %(s1)s
                       WHEN dep_date <= %(now)s::date + %(t2)s THEN %(s2)s ELSE %(s3)s END)
           )
           SELECT DISTINCT ON (g) g, id, origin, dest, dep_date, price_eur, dep_time, dep_not_before, carrier, stops, source, separate_tickets,
                  duration_min, overnight_layover, first_value(arr_date) OVER w AS arr_date, first_value(arr_time) OVER w AS arr_time
           FROM fresh
           WINDOW w AS (PARTITION BY g ORDER BY (arr_time IS NULL), arr_estimated, price_eur, id ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
           ORDER BY g, price_eur, id""",
        args,
    )
    conn.execute(
        """CREATE TEMP TABLE bundles_now AS
           SELECT id, origin, dest, dep_date, price_eur, dep_time, dep_not_before, arr_date, arr_time, carrier, stops, source, separate_tickets,
                  duration_min, overnight_layover, bundle
           FROM fares WHERE active AND bundle IS NOT NULL AND dep_date >= %(now)s::date AND last_seen > %(now)s::timestamptz - make_interval(days => %(s1)s)""",
        args,
    )
    conn.execute(
        """CREATE TEMP TABLE offers_now AS
           SELECT task_key, origin, dest, dep_date, dep_time, ret_date, ret_time, nights, price_eur FROM (
               SELECT *, row_number() OVER (PARTITION BY dest, split_part(task_key, ':', 3), date_trunc('month', dep_date) ORDER BY price_eur) AS rank
               FROM city_offers WHERE dep_date >= %(now)s::date AND seen_at > %(now)s::timestamptz - interval '4 days') o
           WHERE rank <= %(per_month)s""",
        {**args, "per_month": OFFERS_PER_MONTH},
    )
    conn.execute(
        """CREATE TEMP TABLE inputs_now AS
           SELECT 'l'::char(1) AS kind, id::text AS id, origin, dest, hashtextextended(l::text, 0) AS h FROM legs_now l
           UNION ALL SELECT 'b', id::text, origin, dest, hashtextextended(b::text, 0) FROM bundles_now b
           UNION ALL SELECT 'o', task_key || '/' || dest, origin, dest, hashtextextended(o::text, 0) FROM offers_now o"""
    )


OFFERS_PER_MONTH = 6


def changed_routes(conn: Conn) -> set[tuple[str, str]]:
    """Routes whose staged inputs differ from those of the last rebuild: new, gone, or another price, time or arrival."""
    rows = conn.execute(
        """SELECT DISTINCT COALESCE(n.origin, s.origin) AS origin, COALESCE(n.dest, s.dest) AS dest
           FROM inputs_now n FULL JOIN trip_inputs s ON s.kind = n.kind AND s.id = n.id
           WHERE n.h IS DISTINCT FROM s.h"""
    )
    return {(r["origin"], r["dest"]) for r in rows}


def hub_neighbours(conn: Conn, hubs: Collection[str], homes: Collection[str]) -> set[str]:
    """Places with a staged leg to or from one of these hubs, homes left out."""
    rows = conn.execute(
        """SELECT DISTINCT CASE WHEN origin = ANY(%(h)s) THEN dest ELSE origin END AS x FROM legs_now
           WHERE (origin = ANY(%(h)s) OR dest = ANY(%(h)s))""",
        {"h": list(hubs)},
    )
    return {r["x"] for r in rows} - set(homes)


@dataclass(frozen=True)
class Scope:
    """What a partial rebuild loads: legs touching `places`, and the legs between `homes` and `hubs` for self-transfers."""

    places: frozenset[str]
    homes: frozenset[str] = frozenset()
    hubs: frozenset[str] = frozenset()

    def args(self) -> dict[str, Any]:
        return {"p": sorted(self.places), "o": sorted(self.homes), "x": sorted(self.hubs)}


# Legs touching a place, and those between a home and a hub that has a flight to or from one of the places.
_IN_SCOPE = """(origin = ANY(%(p)s) OR dest = ANY(%(p)s)
    OR (origin = ANY(%(o)s) AND dest = ANY(%(x)s) AND dest IN (SELECT n.x FROM near n))
    OR (origin = ANY(%(x)s) AND dest = ANY(%(o)s) AND origin IN (SELECT n.x FROM near n)))"""
_NEAR = """WITH near AS (SELECT DISTINCT CASE WHEN origin = ANY(%(p)s) THEN dest ELSE origin END AS x FROM legs_now
                     WHERE origin = ANY(%(p)s) OR dest = ANY(%(p)s)) """


def load_legs(conn: Conn, config: AppConfig, now: datetime, scope: Scope | None = None, *, staged: bool = False, details: bool = True) -> list[Leg]:
    """Staged legs (all, or those of `scope`), in flight order. Stages first unless `staged`. Without `details` the
    airline and the source stay on the server: the trip engine does not read them."""
    if not staged:
        stage_inputs(conn, config, now)
    where = _IN_SCOPE if scope else "true"
    near = _NEAR if scope else ""
    args = {**(scope.args() if scope else {}), "day": now.date()}
    if details:
        return [_leg(r) for r in conn.execute(f"{near}SELECT {_MESSAGE_COLUMNS} FROM legs_now WHERE {where} ORDER BY g", args)]
    rows = conn.execute(f"{near}SELECT {_PACKED_LEG} AS r FROM legs_now WHERE {where} ORDER BY g", args)
    return [_unpack_leg(r["r"], args["day"]) for r in rows]


# One text field per leg instead of 13: half the bytes, most of them the protocol's own per field. Dates are days after
# `day`, clocks HHMMSS, flags 0/1, empty = unknown.
_PACKED_LEG = """concat_ws('|', id, origin, dest, dep_date - %(day)s::date, price_eur, COALESCE(to_char(dep_time, 'HH24MISS'), ''),
    COALESCE(to_char(dep_not_before, 'HH24MISS'), ''), stops, separate_tickets::int, COALESCE(duration_min::text, ''), overnight_layover::int,
    COALESCE((arr_date - %(day)s::date)::text, ''), COALESCE(to_char(arr_time, 'HH24MISS'), ''))"""


def _clock(text: str) -> time | None:
    return time(int(text[:2]), int(text[2:4]), int(text[4:6])) if text else None


def _unpack_leg(packed: str, day: date) -> Leg:
    i, o, d, dep, price, dep_t, nb, stops, sep, dur, night, arr, arr_t = packed.split("|")
    return Leg(
        id=int(i), origin=o, dest=d, dep_date=day + timedelta(days=int(dep)), price=Decimal(price), dep_time=_clock(dep_t),
        dep_not_before=_clock(nb), arr_date=day + timedelta(days=int(arr)) if arr else None, arr_time=_clock(arr_t), stops=int(stops),
        separate_tickets=sep == "1", duration_min=int(dur) if dur else None, overnight_layover=night == "1",
    )  # fmt: skip


def _leg(r: dict[str, Any]) -> Leg:
    return Leg(
        id=r["id"], origin=r["origin"], dest=r["dest"], dep_date=r["dep_date"], price=r["price_eur"],
        dep_time=r["dep_time"], dep_not_before=r["dep_not_before"], arr_date=r["arr_date"], arr_time=r["arr_time"],
        carrier=r.get("carrier") or "", stops=r["stops"], source=r.get("source") or "", separate_tickets=r["separate_tickets"],
        duration_min=r["duration_min"], overnight_layover=r["overnight_layover"],
    )  # fmt: skip


def load_bundles(
    conn: Conn, config: AppConfig, now: datetime, scope: Scope | None = None, *, staged: bool = False, details: bool = True
) -> list[tuple[Leg, Leg]]:
    """Return tickets, (out, back). Refreshed at least every few days, else the price is not trusted."""
    if not staged:
        stage_inputs(conn, config, now)
    where = "bundle IN (SELECT bundle FROM bundles_now WHERE origin = ANY(%(p)s) OR dest = ANY(%(p)s))" if scope else "true"
    cols = _MESSAGE_COLUMNS if details else _LEG_COLUMNS
    rows = conn.execute(
        f"SELECT {cols}, bundle FROM bundles_now WHERE {where} ORDER BY bundle, dep_date, dep_time", scope.args() if scope else {}
    ).fetchall()
    pairs: dict[str, list[Leg]] = {}
    for r in rows:
        pairs.setdefault(r["bundle"], []).append(_leg(r))
    return [(p[0], p[1]) for p in pairs.values() if len(p) == 2 and p[0].origin != p[1].origin]


def load_offers(conn: Conn, now: datetime, scope: Scope | None = None, *, config: AppConfig | None = None, staged: bool = False) -> list[Offer]:
    """Fresh sweep prices: the cheapest few per destination, sweep band and month (a row costs about 60 bytes of traffic)."""
    if not staged:
        stage_inputs(conn, config or AppConfig(), now)
    where = "dest = ANY(%(p)s)" if scope else "true"
    day = now.date()
    rows = conn.execute(
        f"""SELECT concat_ws('|', origin, dest, dep_date - %(day)s::date, COALESCE(to_char(dep_time, 'HH24MISS'), ''), ret_date - %(day)s::date,
                             COALESCE(to_char(ret_time, 'HH24MISS'), ''), nights, price_eur) AS r
            FROM offers_now WHERE {where} ORDER BY dest, dep_date, ret_date, price_eur, origin""",
        {**(scope.args() if scope else {}), "day": day},
    )
    return [_unpack_offer(r["r"], day) for r in rows]


def _unpack_offer(packed: str, day: date) -> Offer:
    o, d, dep, dep_t, ret, ret_t, nights, price = packed.split("|")
    return Offer(
        task_key="", origin=o, dest=d, dep_date=day + timedelta(days=int(dep)), dep_time=_clock(dep_t), ret_date=day + timedelta(days=int(ret)),
        ret_time=_clock(ret_t), nights=int(nights), price_eur=Decimal(price),
    )  # fmt: skip


def staged_legs_by_id(conn: Conn, ids: Iterable[int]) -> dict[int, Leg]:
    """Legs and ticket halves as the trips use them, with what a message needs on top."""
    wanted = sorted({i for i in ids if i})
    if not wanted:
        return {}
    rows = conn.execute(
        f"""SELECT {_MESSAGE_COLUMNS} FROM legs_now WHERE id = ANY(%(i)s)
            UNION ALL SELECT {_MESSAGE_COLUMNS} FROM bundles_now WHERE id = ANY(%(i)s)""",
        {"i": wanted},
    )
    return {r["id"]: _leg(r) for r in rows}


def commit_inputs(conn: Conn) -> None:
    """The staged inputs become those of the last rebuild. Only differences are written."""
    with conn.transaction():
        conn.execute(
            """DELETE FROM trip_inputs s WHERE NOT EXISTS (SELECT 1 FROM inputs_now n WHERE n.kind = s.kind AND n.id = s.id AND n.h = s.h)"""
        )
        conn.execute(
            """INSERT INTO trip_inputs (kind, id, origin, dest, h)
               SELECT kind, id, origin, dest, h FROM inputs_now n WHERE NOT EXISTS (SELECT 1 FROM trip_inputs s WHERE s.kind = n.kind AND s.id = n.id)"""
        )


@dataclass(frozen=True)
class RebuildState:
    full_at: datetime | None
    inputs: str
    pending: bool


def rebuild_state(conn: Conn) -> RebuildState:
    row = conn.execute("SELECT full_at, inputs, pending FROM trip_rebuild WHERE id = 1").fetchone()
    return RebuildState(row["full_at"], row["inputs"], row["pending"]) if row else RebuildState(None, "", False)


def save_rebuild_state(conn: Conn, *, full_at: datetime | None = None, inputs: str | None = None, pending: bool | None = None) -> None:
    """Only the given fields change."""
    conn.execute(
        """INSERT INTO trip_rebuild (id, full_at, inputs, pending) VALUES (1, %(f)s, COALESCE(%(i)s, ''), COALESCE(%(p)s, false))
           ON CONFLICT (id) DO UPDATE SET full_at = COALESCE(%(f)s, trip_rebuild.full_at), inputs = COALESCE(%(i)s, trip_rebuild.inputs),
               pending = COALESCE(%(p)s, trip_rebuild.pending)""",
        {"f": full_at, "i": inputs, "p": pending},
    )


def inputs_hash(conn: Conn) -> str:
    """Everything besides prices that trips depend on: active watches, settings, departure times. 32 characters travel."""
    row = conn.execute(
        """SELECT md5(concat_ws('#',
               (SELECT string_agg(w::text, '|' ORDER BY w.id) FROM watches w JOIN users u ON u.id = w.owner WHERE w.active AND u.active),
               (SELECT string_agg(key || '=' || value::text, '|' ORDER BY key) FROM app_settings),
               (SELECT string_agg(s::text, '|' ORDER BY s.iata) FROM origin_settings s))) AS h"""
    ).fetchone()
    assert row is not None
    return row["h"]


def retire_bundles(conn: Conn, dest: str, origins: Sequence[str], out: date, back: date, keep: Sequence[str]) -> int:
    """After a detail search: other stored tickets for the same dates are gone or dearer than its answer."""
    cur = conn.execute(
        """UPDATE fares SET active = false WHERE active AND NOT bundle = ANY(%s) AND bundle IN (
               SELECT o.bundle FROM fares o JOIN fares b ON b.bundle = o.bundle AND b.origin = o.dest
               WHERE o.dest = %s AND o.origin = ANY(%s) AND o.dep_date = %s AND b.dep_date = %s)""",
        (list(keep), dest, list(origins), out, back),
    )
    return cur.rowcount


# --- sweeps ------------------------------------------------------------------------------------------


def add_stations(conn: Conn, stations: Iterable[Station]) -> list[str]:
    """Airports nobody seeded. The time zone is the nearest known airport's, preferably of the same country."""
    added = []
    for s in {s.iata: s for s in stations}.values():
        row = conn.execute(
            """INSERT INTO airports (iata, name, city, country, country_code, lat, lon, tz)
               SELECT %(i)s, %(n)s, %(c)s, %(co)s, %(cc)s, %(la)s, %(lo)s, COALESCE(
                   (SELECT tz FROM airports ORDER BY (country_code <> %(cc)s), (lat - %(la)s) ^ 2 + ((lon - %(lo)s) * cos(radians(%(la)s))) ^ 2 LIMIT 1), 'UTC')
               ON CONFLICT (iata) DO NOTHING RETURNING iata""",
            {"i": s.iata, "n": s.name, "c": s.city, "co": s.country, "cc": s.country_code[:2], "la": s.lat, "lo": s.lon},
        ).fetchone()
        if row:
            added.append(row["iata"])
    return added


def save_offers(conn: Conn, task_key: str, offers: Sequence[Offer], now: datetime) -> tuple[int, int]:
    """The sweep's answer replaces its previous one. Returns (seen, changed prices)."""
    with conn.transaction(), conn.cursor() as cur:
        old = {r["dest"]: r["price_eur"] for r in cur.execute("SELECT dest, price_eur FROM city_offers WHERE task_key = %s", (task_key,))}
        cur.execute("DELETE FROM city_offers WHERE task_key = %s AND NOT dest = ANY(%s)", (task_key, [o.dest for o in offers]))
        cur.executemany(
            """INSERT INTO city_offers (task_key, dest, origin, dep_date, dep_time, ret_date, ret_time, nights, price_eur, max_stops, first_seen, seen_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (task_key, dest) DO UPDATE SET origin = EXCLUDED.origin, dep_date = EXCLUDED.dep_date, dep_time = EXCLUDED.dep_time,
                   ret_date = EXCLUDED.ret_date, ret_time = EXCLUDED.ret_time, nights = EXCLUDED.nights, price_eur = EXCLUDED.price_eur,
                   max_stops = EXCLUDED.max_stops, seen_at = EXCLUDED.seen_at""",
            [
                (task_key, o.dest, o.origin, o.dep_date, o.dep_time, o.ret_date, o.ret_time, o.nights, o.price_eur, o.max_stops, now, now)
                for o in offers
            ],
        )
    return len(offers), sum(old.get(o.dest) != o.price_eur for o in offers)


def drop_offer(conn: Conn, dest: str, out_date: date, ret_date: date) -> None:
    conn.execute("DELETE FROM city_offers WHERE dest = %s AND dep_date = %s AND ret_date = %s", (dest, out_date, ret_date))


def drop_past_offers(conn: Conn, now: datetime) -> None:
    conn.execute("DELETE FROM city_offers WHERE dep_date < %s::date", (now,))


def snapshot_offers(conn: Conn, now: datetime) -> None:
    """Today's median return price per destination and departure month."""
    conn.execute(
        """INSERT INTO city_month_daily (dest, dep_month, day, median_price, n)
           SELECT dest, date_trunc('month', dep_date)::date, %(now)s::date, percentile_cont(0.5) WITHIN GROUP (ORDER BY price_eur), count(*)
           FROM city_offers WHERE dep_date >= %(now)s::date AND seen_at > %(now)s::timestamptz - interval '2 days' GROUP BY 1, 2
           ON CONFLICT (dest, dep_month, day) DO UPDATE SET median_price = EXCLUDED.median_price, n = EXCLUDED.n""",
        {"now": now},
    )


def load_leads(conn: Conn, now: datetime, limit: int, bridge_boost: float = 0) -> list[dict[str, Any]]:
    """Best sweep finds of the last trip computation whose flights are not known yet, one per destination and band.
    Places the owner has visited are never looked up: they never make a message."""
    rows = conn.execute(
        f"""SELECT * FROM (
               SELECT DISTINCT ON (c.watch_id, c.dest_in, c.band) c.watch_id, c.band, c.origin, c.dest_in AS dest, c.out_date, c.ret_date,
                      c.total_eur, c.deal_score, c.deal_score + CASE WHEN c.bridge <> '' THEN %(boost)s ELSE 0 END AS rank
               FROM trip_cache c JOIN watches w ON w.id = c.watch_id JOIN airports a ON a.iata = c.dest_in
               WHERE c.kind = 'offer' AND c.shown AND c.out_date >= %(now)s::date AND c.deal_score IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM visited v WHERE v.owner = w.owner AND v.metro = {METRO_SQL})
               ORDER BY c.watch_id, c.dest_in, c.band, rank DESC) x
           ORDER BY rank DESC LIMIT %(limit)s""",
        {"now": now, "limit": limit, "boost": bridge_boost},
    )
    return list(rows)


METRO_SQL = "a.metro"


def load_world_dests(conn: Conn, now: datetime | None = None, tips_days: int = 14, tips_max: int = 20, min_km: float = 2500) -> dict[str, list[str]]:
    """Airports the World sweeps ask for by name, per distance class: the fixed list, plus far places of recent tips
    (the `tips_max` latest of `tips_days`, at least `min_km` from Basel; 6,000 km and more are 'far')."""
    rows = conn.execute(
        f"""SELECT iata, world FROM airports WHERE world IS NOT NULL
            UNION ALL
            SELECT t.dest, CASE WHEN k.km >= 6000 THEN 'far' ELSE 'mid' END FROM (
                SELECT dest, max(seen_at) AS seen FROM tips WHERE seen_at > %(since)s GROUP BY dest ORDER BY seen DESC, dest LIMIT %(n)s
            ) t JOIN airports d ON d.iata = t.dest AND d.world IS NULL JOIN airports o ON o.iata = 'BSL', LATERAL (SELECT {_KM} AS km) k
            WHERE k.km >= %(km)s
            ORDER BY iata""",
        {"since": (now or datetime.now(UTC)) - timedelta(days=tips_days), "n": tips_max, "km": min_km},
    )
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["world"], []).append(r["iata"])
    return out


def save_tips(conn: Conn, found: Iterable[tuple[str, Any]], now: datetime) -> list[str]:
    """Stores (airport, tips.Item); a tip keeps the time it was first seen. Returns the places that are new since
    yesterday. Tips older than 60 days are removed."""
    rows = [(iata, item.link, item.source, item.title[:300], now) for iata, item in found]
    new: list[str] = []
    if rows:
        known = {r["dest"] for r in conn.execute("SELECT DISTINCT dest FROM tips WHERE seen_at > %s", (now - timedelta(days=1),))}
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO tips (dest, link, source, title, seen_at) SELECT %s, %s, %s, %s, %s
                   WHERE EXISTS (SELECT 1 FROM airports WHERE iata = %s) ON CONFLICT (dest, link) DO NOTHING""",
                [(*r, r[0]) for r in rows],
            )
        new = sorted({iata for iata, *_ in rows} - known)
    conn.execute("DELETE FROM tips WHERE seen_at < %s", (now - timedelta(days=60),))
    return new


_KM = """12742 * asin(sqrt(sin(radians(d.lat - o.lat) / 2) ^ 2
         + cos(radians(o.lat)) * cos(radians(d.lat)) * sin(radians(d.lon - o.lon) / 2) ^ 2))"""


def _prior_sql(prior: Prior) -> str:
    """The distance prior as an expression over `km`. Numbers only, from a validated model."""
    (b1, b2), base, rate = prior.borders_km, prior.base, prior.per_km
    return (
        f"GREATEST(CASE WHEN km < {b1:f} THEN {base[0]:f} + {rate[0]:f} * km WHEN km < {b2:f} THEN {base[1]:f} + {rate[1]:f} * km "
        f"ELSE {base[2]:f} + {rate[2]:f} * km END, 10)"
    )


def deal_stats(conn: Conn, homes: Sequence[str], prior: Prior, now: datetime, places: Collection[str] | None = None) -> Stats:
    """Usual prices for the deal engine. Aggregated on the server: a few thousand small rows, or only those of `places`
    (destinations being rebuilt: their routes, countries and, for Tunisia, its own numbers)."""
    stats = Stats()
    usual = _prior_sql(prior)
    only = places is not None
    chosen = sorted(places or ())
    p = {"h": list(homes), "now": now, "p": chosen, "only": only}
    in_countries = "(NOT %(only)s OR d.country_code IN (SELECT country_code FROM airports WHERE iata = ANY(%(p)s)))"
    for direction, home, away in (("out", "origin", "dest"), ("back", "dest", "origin")):
        for r in conn.execute(
            f"""SELECT cc, m, percentile_cont(0.5) WITHIN GROUP (ORDER BY price / ({usual} / 2)) AS factor, count(*) AS n
                FROM (SELECT d.country_code AS cc, extract(month FROM f.dep_date)::int AS m, f.price::float8 AS price, {_KM} AS km
                      FROM (SELECT {home} AS home, {away} AS away, dep_date, min(price_eur) AS price FROM fares
                            WHERE bundle IS NULL AND {home} = ANY(%(h)s) AND last_seen > %(now)s::timestamptz - interval '60 days'
                            GROUP BY {home}, {away}, dep_date, COALESCE(group_id, id)) f
                      JOIN airports o ON o.iata = f.home JOIN airports d ON d.iata = f.away WHERE {in_countries}) x GROUP BY 1, 2""",
            p,
        ):
            stats.leg_country[r["cc"], r["m"], direction] = Sample(float(r["factor"]), r["n"])  # type: ignore[index]
    for r in conn.execute(
        """SELECT origin, dest, extract(month FROM dep_month)::int AS m, percentile_cont(0.5) WITHIN GROUP (ORDER BY median_price) AS median,
                  count(DISTINCT day) AS n
           FROM route_month_daily WHERE (origin = ANY(%(h)s) OR dest = ANY(%(h)s)) AND day > %(now)s::date - 400
             AND (NOT %(only)s OR origin = ANY(%(p)s) OR dest = ANY(%(p)s)) GROUP BY 1, 2, 3""",
        p,
    ):
        stats.leg_route[r["origin"], r["dest"], r["m"]] = Sample(float(r["median"]), r["n"])
    for r in conn.execute(
        f"""SELECT cc, m, percentile_cont(0.5) WITHIN GROUP (ORDER BY price / {usual}) AS factor, count(*) AS n
            FROM (SELECT d.country_code AS cc, extract(month FROM f.dep_date)::int AS m, f.price_eur::float8 AS price, {_KM} AS km
                  FROM city_offers f JOIN airports o ON o.iata = f.origin JOIN airports d ON d.iata = f.dest
                  WHERE f.seen_at > %(now)s::timestamptz - interval '30 days' AND {in_countries}) x GROUP BY 1, 2""",
        p,
    ):
        stats.trip_country[r["cc"], r["m"]] = Sample(float(r["factor"]), r["n"])
    for r in conn.execute(
        """SELECT dest, extract(month FROM dep_month)::int AS m, percentile_cont(0.5) WITHIN GROUP (ORDER BY median_price) AS median, count(DISTINCT day) AS n
           FROM city_month_daily WHERE day > %(now)s::date - 400 AND (NOT %(only)s OR dest = ANY(%(p)s)) GROUP BY 1, 2""",
        p,
    ):
        stats.trip_route[r["dest"], r["m"]] = Sample(float(r["median"]), r["n"])
    if not only or _any_in_tunisia(conn, chosen):
        _tunisia_stats(conn, stats, now)
    return stats


def _any_in_tunisia(conn: Conn, places: list[str]) -> bool:
    row = conn.execute("SELECT EXISTS (SELECT 1 FROM airports WHERE iata = ANY(%s) AND country_code = %s) AS x", (places, TUNISIA)).fetchone()
    return bool(row and row["x"])


def _tunisia_stats(conn: Conn, stats: Stats, now: datetime) -> None:
    """Medians of the trips stored by the last run (sweep prices without flights left out), and the lowest prices
    stored until yesterday: today's own find must not be what it is compared with."""
    trips = """WITH t AS (
                   SELECT DISTINCT ON (trip_key) origin, dest_in AS dest, extract(month FROM out_date)::int AS m, total_eur AS price
                   FROM trip_cache JOIN airports a ON a.iata = dest_in
                   WHERE a.country_code = %(tn)s AND kind <> 'offer' AND shown ORDER BY trip_key, total_eur)"""
    args = {"tn": TUNISIA, "until": now - timedelta(days=1)}
    for r in conn.execute(
        trips + " SELECT origin, dest, m, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS median, count(*) AS n FROM t GROUP BY 1, 2, 3", args
    ):
        stats.tunisia_route[r["origin"], r["dest"], r["m"]] = Sample(float(r["median"]), r["n"])
    for r in conn.execute(
        trips
        + """ SELECT m.m, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS median, count(*) AS n
              FROM generate_series(1, 12) AS m(m) JOIN t ON (t.m - m.m + 12) %% 12 IN (0, 1, 11) GROUP BY 1""",
        args,
    ):
        stats.tunisia_month[r["m"]] = Sample(float(r["median"]), r["n"])
    for r in conn.execute(
        """SELECT f.origin, f.dest, extract(month FROM f.dep_date)::int AS m, f.bundle IS NOT NULL AS ticket,
                  f.dest IN (SELECT iata FROM airports WHERE country_code = %(tn)s) AS out, min(h.price_eur)::float8 AS lowest
           FROM fares f JOIN fare_history h ON h.fare_id = f.id
           WHERE h.seen_at <= %(until)s AND (f.origin IN (SELECT iata FROM airports WHERE country_code = %(tn)s)
                                             OR f.dest IN (SELECT iata FROM airports WHERE country_code = %(tn)s))
           GROUP BY 1, 2, 3, 4, 5""",
        args,
    ):
        key = (r["origin"], r["dest"], r["m"])
        if not r["ticket"]:
            stats.lowest_leg[key] = r["lowest"]
        elif r["out"]:
            stats.lowest_ticket[key] = 2 * r["lowest"]  # each half carries half of the ticket's price
    for r in conn.execute(
        """SELECT o.origin, o.dest, extract(month FROM o.dep_date)::int AS m, min(o.price_eur)::float8 AS lowest
           FROM city_offers o JOIN airports a ON a.iata = o.dest
           WHERE a.country_code = %(tn)s AND o.first_seen <= %(until)s GROUP BY 1, 2, 3""",
        args,
    ):
        key, low = (r["origin"], r["dest"], r["m"]), float(r["lowest"])
        stats.lowest_ticket[key] = min(low, stats.lowest_ticket.get(key, low))


def calibration_points(conn: Conn, homes: Sequence[str]) -> list[tuple[float, float]]:
    """(km, usual return price): the median of every sweep destination and month, and of every stored one-way pair."""
    rows = conn.execute(
        """WITH legs AS (
               SELECT origin, dest, date_trunc('month', dep_date) AS m, percentile_cont(0.5) WITHIN GROUP (ORDER BY price_eur) AS p, count(*) AS n
               FROM fares WHERE stops = 0 AND bundle IS NULL GROUP BY 1, 2, 3
           ), points AS (
               SELECT o.origin, o.dest, o.p + b.p AS p FROM legs o JOIN legs b ON b.origin = o.dest AND b.dest = o.origin AND b.m = o.m
               WHERE o.origin = ANY(%(h)s) AND least(o.n, b.n) >= 4
               UNION ALL
               SELECT min(origin), dest, percentile_cont(0.5) WITHIN GROUP (ORDER BY price_eur) FROM city_offers GROUP BY dest, date_trunc('month', dep_date)
           )
           SELECT """
        + _KM
        + """ AS km, p.p
           FROM points p JOIN airports o ON o.iata = p.origin JOIN airports d ON d.iata = p.dest""",
        {"h": list(homes)},
    )
    return [(float(r["km"]), float(r["p"])) for r in rows]


def cheapest_by_route(conn: Conn, today: date) -> tuple[dict[tuple[str, str], Decimal], dict[tuple[str, str], Decimal]]:
    """Lowest current price per route: (direct, with stops)."""
    rows = conn.execute(
        "SELECT origin, dest, stops > 0 AS connecting, min(price_eur) AS p FROM fares WHERE active AND bundle IS NULL AND dep_date >= %s GROUP BY 1, 2, 3",
        (today,),
    ).fetchall()
    direct, connecting = ({(r["origin"], r["dest"]): r["p"] for r in rows if r["connecting"] is flag} for flag in (False, True))
    return direct, connecting


def fares_by_id(conn: Conn, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """Fares of a message. A flight number the cheapest source does not tell comes from another one of the same flight."""
    rows = conn.execute(
        """SELECT f.*, COALESCE(NULLIF(f.flight_no, ''), (SELECT g.flight_no FROM fares g WHERE g.group_id = f.group_id AND g.flight_no <> ''
                                                          ORDER BY g.last_seen DESC LIMIT 1), '') AS flight_no
           FROM fares f WHERE f.id = ANY(%s)""",
        (list(set(ids)),),
    )
    return {r["id"]: r for r in rows}


def snapshot_medians(conn: Conn, now: datetime) -> None:
    """Today's median price per route and departure month."""
    conn.execute(
        """INSERT INTO route_month_daily (origin, dest, dep_month, day, median_price, n)
           SELECT origin, dest, date_trunc('month', dep_date)::date, %(now)s::date,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY price_eur), count(*)
           FROM (SELECT origin, dest, dep_date, min(price_eur) AS price_eur   -- one price per flight, not per source
                 FROM fares WHERE active AND bundle IS NULL AND stops = 0 AND dep_date >= %(now)s::date
                              AND last_seen > %(now)s::timestamptz - interval '14 days'
                 GROUP BY origin, dest, dep_date, COALESCE(group_id, id)) f
           GROUP BY 1, 2, 3
           ON CONFLICT (origin, dest, dep_month, day) DO UPDATE SET median_price = EXCLUDED.median_price, n = EXCLUDED.n""",
        {"now": now},
    )


# --- trips and alerts --------------------------------------------------------------------------------


_TRIP_COLUMNS = (
    "watch_id, trip_key, vacation_days, vacation_estimated, origin, dest_in, dest_out, return_to, out_date, ret_date, "
    "nights, pattern, total_eur, max_allowed_eur, open_jaw, self_transfer, stops, out_fare_ids, ret_fare_ids, warnings, computed_at, "
    "kind, band, offer, expected_eur, deal_pct, deal_score, deal_label, bridge, rank_score, deal_raw"
)

# Which trips a watch shows (docs/DECISIONS.md 78). World: the best `limit` by score, every destination at least once;
# the others: the cheapest `limit`. Only rows whose flag changes are written.
_SHOWN_WORLD = """
WITH r AS (
    SELECT trip_key, vacation_days, rank_score, total_eur, out_date, count(*) OVER () AS n,
           row_number() OVER (PARTITION BY dest_in ORDER BY rank_score DESC, total_eur, out_date, trip_key COLLATE "C") = 1 AS first
    FROM trip_cache WHERE watch_id = %(w)s
), f AS (
    SELECT trip_key, vacation_days, n, first, count(*) FILTER (WHERE first) OVER () AS firsts,
           row_number() OVER (PARTITION BY first ORDER BY rank_score DESC, total_eur, out_date, trip_key COLLATE "C") AS k
    FROM r
)
UPDATE trip_cache c SET shown = (f.n <= %(limit)s OR f.first OR f.k <= %(limit)s - f.firsts)
FROM f WHERE c.watch_id = %(w)s AND c.trip_key = f.trip_key AND c.vacation_days = f.vacation_days
  AND c.shown IS DISTINCT FROM (f.n <= %(limit)s OR f.first OR f.k <= %(limit)s - f.firsts)
"""
_SHOWN_CHEAPEST = """
WITH r AS (
    SELECT trip_key, vacation_days, row_number() OVER (ORDER BY total_eur, out_date, trip_key COLLATE "C", vacation_days) AS k
    FROM trip_cache WHERE watch_id = %(w)s
)
UPDATE trip_cache c SET shown = r.k <= %(limit)s
FROM r WHERE c.watch_id = %(w)s AND c.trip_key = r.trip_key AND c.vacation_days = r.vacation_days AND c.shown IS DISTINCT FROM (r.k <= %(limit)s)
"""


def save_trips(
    conn: Conn,
    watch: Watch,
    trips: Sequence[Trip],
    now: datetime,
    places: Collection[str] | None = None,
    *,
    limit: int = 6000,
    bridge_boost: float = 0,
) -> None:
    """Replaces the watch's trips (those to `places` only, when given), then decides which ones it shows."""
    world = watch.mode == "world"
    with conn.transaction(), conn.cursor() as cur:
        if places is None:
            cur.execute("DELETE FROM trip_cache WHERE watch_id = %s", (watch.id,))
        else:
            cur.execute("DELETE FROM trip_cache WHERE watch_id = %s AND dest_in = ANY(%s)", (watch.id, sorted(places)))
        with cur.copy(f"COPY trip_cache ({_TRIP_COLUMNS}) FROM STDIN") as copy:
            for t in trips:
                copy.write_row(
                    (
                        watch.id, t.key, t.vacation.days, t.vacation.estimated, t.out.origin, t.out.dest, t.ret.origin,
                        t.ret.dest, t.out_date, t.ret_date, t.nights, t.pattern, t.total, t.limit, t.open_jaw,
                        t.self_transfer or t.separate_tickets, t.stops, [x.id for x in t.out.legs if x.id], [x.id for x in t.ret.legs if x.id],
                        list(t.warnings), now, t.kind, t.band, _offer_json(t), *_deal_columns(t), t.bridge,
                        rank_score(t, bridge_boost) if world else None, _deal_raw(t),
                    )
                )  # fmt: skip
        cur.execute(_SHOWN_WORLD if world else _SHOWN_CHEAPEST, {"w": watch.id, "limit": limit})


def rank_score(t: Trip, bridge_boost: float) -> float:
    """World's order, best first (world.prune)."""
    return (t.deal.score if t.deal else 0.0) + (bridge_boost / 100 if t.bridge else 0.0)


def _deal_raw(t: Trip) -> list[float] | None:
    d = t.deal
    return [d.pct, d.score, float(d.penalty), d.weight] if d else None


def shown_counts(conn: Conn) -> dict[int, int]:
    return {r["watch_id"]: r["n"] for r in conn.execute("SELECT watch_id, count(*) FILTER (WHERE shown)::int AS n FROM trip_cache GROUP BY 1")}


def alert_trips(conn: Conn, config: AppConfig, today: date) -> dict[int, list[Trip]]:
    """What alerts.choose looks at, without legs: a trip's route and dates come from its key, its price sits on the first leg.
    `full_trip` brings back the real legs of the one that is sent.

    Each row carries the cheapest stored price of the same place on dates more than a week away (`other_low`, on
    `other_dates` dates): what a possible mistake fare is measured against. The server leaves out what can never make
    a message by alerts.candidates' rules, with limits at least as wide (alerts.candidates decides on the rest): sweep
    prices, past trips, Tunisia trips with too many vacation days, trips over every price limit that are no possible
    mistake fare, and what was reported before and is not clearly cheaper since (alerts.is_repeat).
    """
    rows = conn.execute(
        f"""WITH sent AS (
               SELECT w.owner, a.trip_key, min(a.dest) AS dest, min(a.out_date) AS out_date, min(a.ret_date) AS ret_date, min(a.price_eur) AS p
               FROM alerts_sent a JOIN watches w ON w.id = a.watch_id
               WHERE a.out_date IS NULL OR a.out_date >= current_date - 1 GROUP BY 1, 2
           )
           SELECT c.watch_id, c.trip_key, c.vacation_days::float8 AS vacation_days, c.vacation_estimated, c.nights, c.total_eur,
                  c.kind, c.band, c.expected_eur, c.deal_label, c.deal_raw, c.bridge, c.max_allowed_eur, r.low AS other_low, r.n AS other_dates
           FROM trip_cache c JOIN watches w ON w.id = c.watch_id JOIN users u ON u.id = w.owner
                LEFT JOIN airports o ON o.iata = c.origin LEFT JOIN airports d ON d.iata = c.dest_in,
                LATERAL (SELECT min(x.total_eur) AS low, count(DISTINCT x.out_date)::int AS n FROM trip_cache x
                         WHERE x.watch_id = c.watch_id AND x.dest_in = c.dest_in AND x.out_date >= %(today)s
                           AND abs(x.out_date - c.out_date) > 7) r
           WHERE c.shown AND w.active AND u.active AND w.alerts_enabled AND c.kind <> 'offer' AND c.out_date >= %(today)s
             AND (w.mode <> 'tunisia' OR c.vacation_days < %(tv)s)
             AND (c.total_eur <= CASE WHEN w.mode = 'tunisia' THEN least(w.alert_below_eur, c.max_allowed_eur)
                                      WHEN c.dest_in = ANY(%(prio)s) THEN %(prio_eur)s
                                      ELSE greatest(%(eur)s, %(per100)s * COALESCE({_KM}, 0) / 100 + 1) END
                  OR (r.n >= %(dates)s AND c.total_eur <= %(factor)s * r.low))
             AND NOT EXISTS (
                 SELECT 1 FROM sent s WHERE s.owner = w.owner AND (
                     (s.trip_key = c.trip_key AND c.total_eur > s.p - %(redrop)s)
                     OR (s.trip_key <> c.trip_key AND s.dest = c.dest_in AND s.out_date IS NOT NULL AND s.ret_date IS NOT NULL
                         AND s.out_date <= c.ret_date AND c.out_date <= s.ret_date
                         AND c.total_eur - s.p > -%(redrop)s AND c.total_eur - s.p <= %(group)s)))
           ORDER BY c.watch_id, c.total_eur, c.trip_key""",
        {
            "today": today,
            "tv": config.tunisia_vacation_below,
            "prio": [d.upper() for d in config.priority_dests],
            "prio_eur": Decimal(str(config.priority_alert_eur)),
            "eur": Decimal(str(config.europe_alert_eur)),
            "per100": config.unusual_eur_per_100km,
            "dates": config.mistake_min_dates,
            "factor": Decimal(str(config.mistake_factor)),
            "redrop": config.alert_redrop_eur,
            "group": config.alert_group_eur,
        },
    ).fetchall()
    found: dict[int, list[Trip]] = {}
    for r in rows:
        found.setdefault(r["watch_id"], []).append(_stored_trip(r))
    return found


def _stored_trip(r: dict[str, Any]) -> Trip:
    deal = None
    if r["expected_eur"] is not None and r["deal_raw"]:
        pct, score, penalty, weight = r["deal_raw"]
        deal = Deal(expected=r["expected_eur"], pct=pct, score=score, penalty=Decimal(str(round(penalty, 2))), label=r["deal_label"], weight=weight)
    out, ret = r["trip_key"].split("|")
    return Trip(
        _key_journey(out, r["total_eur"]), _key_journey(ret, Decimal(0)), VacationCost(r["vacation_days"], r["vacation_estimated"]), r["nights"], "",
        r.get("max_allowed_eur") or r["total_eur"], kind=r["kind"], band=r["band"], deal=deal, bridge=r["bridge"],
        other_low=r.get("other_low"), other_dates=r.get("other_dates") or 0,
    )  # fmt: skip


def _key_journey(key: str, price: Decimal) -> Journey:
    """'BSL-STN:2027-01-08,STN-DUB:2027-01-09' (Journey.key) as legs without details."""
    legs = []
    for i, part in enumerate(key.split(",")):
        route, day = part.split(":")
        origin, dest = route.split("-")
        legs.append(Leg(id=0, origin=origin, dest=dest, dep_date=date.fromisoformat(day), price=price if i == 0 else Decimal(0)))
    return Journey(tuple(legs))


def full_trip(conn: Conn, watch_id: int, trip: Trip) -> Trip | None:
    """The trip with the legs it was built from (as staged), for the message. None if one of them is gone."""
    row = conn.execute(
        "SELECT out_fare_ids, ret_fare_ids FROM trip_cache WHERE watch_id = %s AND trip_key = %s AND vacation_days = %s",
        (watch_id, trip.key, Decimal(str(trip.vacation.days))),
    ).fetchone()
    if row is None:
        return None
    out_ids, ret_ids = row["out_fare_ids"], row["ret_fare_ids"]
    legs = staged_legs_by_id(conn, [*out_ids, *ret_ids])
    if not all(i in legs for i in (*out_ids, *ret_ids)):
        return None
    real = replace(trip, out=Journey(tuple(legs[i] for i in out_ids)), ret=Journey(tuple(legs[i] for i in ret_ids)))
    return real if real.key == trip.key and real.total == trip.total else None


def detail_targets(conn: Conn, today: date, limit: int, modes: Sequence[str] = ("tunisia", "explore")) -> list[tuple[str, str, date]]:
    """Google legs without flight details, in order of the cheapest affordable stored trip using them."""
    rows = conn.execute(
        """SELECT f.origin, f.dest, f.dep_date FROM (
               SELECT c.total_eur, c.out_date, c.trip_key, x.id, x.n
               FROM trip_cache c JOIN watches w ON w.id = c.watch_id,
                    unnest(c.out_fare_ids || c.ret_fare_ids) WITH ORDINALITY AS x(id, n)
               WHERE c.shown AND w.active AND w.mode = ANY(%(m)s) AND c.total_eur <= c.max_allowed_eur AND c.out_date >= %(t)s) t
           JOIN fares f ON f.id = t.id
           WHERE f.source = 'google' AND f.dep_time IS NULL
           GROUP BY f.origin, f.dest, f.dep_date
           ORDER BY min(t.total_eur), min(t.out_date), min(t.trip_key COLLATE "C"), f.dep_date LIMIT %(n)s""",
        {"m": list(modes), "t": today, "n": limit},
    )
    return [(r["origin"], r["dest"], r["dep_date"]) for r in rows]


def _deal_columns(t: Trip) -> tuple[Any, ...]:
    d = t.deal
    return (d.expected, round(100 * d.pct, 1), round(100 * d.score, 1), d.label) if d else (None, None, None, "")


def _offer_json(t: Trip) -> str | None:
    """A sweep price has no fares rows: its two directions travel with the trip."""
    if t.kind != "offer":
        return None
    return json.dumps(
        [
            {
                "origin": x.origin, "dest": x.dest, "dep_date": x.dep_date.isoformat(), "dep_time": x.dep_time.isoformat() if x.dep_time else None,
                "arr_date": x.arr_date.isoformat() if x.arr_date else None, "arr_time": x.arr_time.isoformat() if x.arr_time else None,
                "price": float(x.price), "booking_url": booking_url(t.out.origin, t.out.dest, t.out_date, t.ret_date),
            }
            for x in (t.out.first, t.ret.first)
        ]
    )  # fmt: skip


@dataclass(frozen=True)
class Sent:
    """An alert that went out."""

    trip_key: str
    dest: str | None
    out_date: date | None
    ret_date: date | None
    price: Decimal


def alerts_of(conn: Conn, owner: int) -> list[Sent]:
    """Lowest price per trip ever reported to this person, upcoming trips only (and old rows without dates)."""
    rows = conn.execute(
        """SELECT a.trip_key, min(a.dest) AS dest, min(a.out_date) AS out_date, min(a.ret_date) AS ret_date, min(a.price_eur) AS p
           FROM alerts_sent a JOIN watches w ON w.id = a.watch_id
           WHERE w.owner = %s AND (a.out_date IS NULL OR a.out_date >= current_date - 1) GROUP BY 1""",
        (owner,),
    )
    return [Sent(r["trip_key"], r["dest"], r["out_date"], r["ret_date"], r["p"]) for r in rows]


def record_alerts(conn: Conn, rows: Iterable[tuple[int, Trip, str, str]], now: datetime) -> None:
    """(watch, trip, reason, delivery)"""
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO alerts_sent (watch_id, trip_key, reason, price_eur, delivery, sent_at, dest, out_date, ret_date)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [(w, t.key, reason, t.total, delivery, now, t.out.dest, t.out_date, t.ret_date) for w, t, reason, delivery in rows],
        )


# --- scheduling, runs, health ------------------------------------------------------------------------


def load_fetch_state(conn: Conn, keys: Collection[str] | None = None) -> dict[str, dict[str, Any]]:
    """State of these tasks (default: all). The last success travels as microseconds: exact, and half the size of a timestamp."""
    rows = conn.execute(
        """SELECT task_key, (extract(epoch FROM last_ok_at) * 1000000)::bigint AS ok_us, fails, last_count FROM fetch_state
           WHERE %(all)s OR task_key = ANY(%(k)s)""",
        {"all": keys is None, "k": sorted(keys or ())},
    )
    return {
        r["task_key"]: {
            "last_ok_at": None if r["ok_us"] is None else EPOCH + timedelta(microseconds=r["ok_us"]),
            "fails": r["fails"],
            "last_count": r["last_count"],
        }
        for r in rows
    }


EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def save_fetch_state(conn: Conn, key: str, now: datetime, ok: bool, count: int = 0) -> None:
    conn.execute(
        """INSERT INTO fetch_state (task_key, last_ok_at, last_try_at, fails, last_count)
           VALUES (%(k)s, CASE WHEN %(ok)s THEN %(now)s::timestamptz END, %(now)s, CASE WHEN %(ok)s THEN 0 ELSE 1 END, %(n)s)
           ON CONFLICT (task_key) DO UPDATE SET
               last_ok_at = COALESCE(EXCLUDED.last_ok_at, fetch_state.last_ok_at), last_try_at = EXCLUDED.last_try_at,
               lease_owner = NULL, lease_until = NULL,
               fails = CASE WHEN %(ok)s THEN 0 ELSE fetch_state.fails + 1 END,
               last_count = CASE WHEN %(ok)s THEN %(n)s ELSE fetch_state.last_count END""",
        {"k": key, "ok": ok, "now": now, "n": count},
    )


def start_run(conn: Conn, group: UUID, kind: str, trigger: str, source: str, now: datetime, worker: str = "") -> int:
    row = conn.execute(
        "INSERT INTO runs (run_group, kind, trigger, source, started_at, worker) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (group, kind, trigger, source, now, worker),
    ).fetchone()
    assert row is not None
    return row["id"]


def finish_run(conn: Conn, run_id: int, status: str, seconds: float, **fields: Any) -> None:
    allowed = ("requests", "errors", "tasks_done", "tasks_due", "fares_seen", "fares_changed", "alerts", "notes", "egress_bytes")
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


# --- network transfer --------------------------------------------------------------------------------


def add_egress(conn: Conn, now: datetime, size: int, queries: int, reader: str = "fetcher") -> None:
    conn.execute(
        """INSERT INTO egress_daily (day, reader, bytes, queries) VALUES ((%(now)s::timestamptz AT TIME ZONE 'UTC')::date, %(r)s, %(b)s, %(q)s)
           ON CONFLICT (day, reader) DO UPDATE SET bytes = egress_daily.bytes + EXCLUDED.bytes, queries = egress_daily.queries + EXCLUDED.queries""",
        {"now": now, "r": reader, "b": size, "q": queries},
    )


def egress_estimate(conn: Conn, now: datetime) -> tuple[int, int]:
    """(used, projected) bytes of this month; see db/migrations/007."""
    row = conn.execute("SELECT used, projected FROM egress_estimate(%s)", (now,)).fetchone()
    assert row is not None
    return int(row["used"] or 0), int(row["projected"] or 0)
