"""Monthly housekeeping. Deletes nothing unless `--confirm` is given (PLAN §10: ask before deleting history)."""

from __future__ import annotations

from datetime import datetime

from . import db
from .config import AppConfig


def report(conn: db.Conn, config: AppConfig) -> dict[str, float]:
    size = db.db_size_mb(conn)
    row = conn.execute("SELECT count(*) AS n FROM fare_history").fetchone()
    old = conn.execute("SELECT count(*) AS n FROM fares WHERE dep_date < current_date - 90").fetchone()
    assert row is not None and old is not None
    return {"size_mb": round(size, 1), "pct": round(100 * size / config.db_limit_mb, 1), "history_rows": row["n"], "departed_fares": old["n"]}


def purge(conn: db.Conn, now: datetime, keep_days: int = 90) -> int:
    """Removes fares (and their history) of flights that departed more than `keep_days` ago."""
    cur = conn.execute("DELETE FROM fares WHERE dep_date < %s::date - %s", (now, keep_days))
    return cur.rowcount
