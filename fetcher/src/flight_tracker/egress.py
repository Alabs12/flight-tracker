"""What the database sends back, per calling function. Neon's free plan bills it as network transfer (5 GB a month).

Every query of a connection made by `db.connect` is measured from its result as it arrived: the bytes of every value
plus the framing of the Postgres protocol (a header per row and a length per field). TLS adds a few percent on top.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Self

import psycopg
from psycopg.pq.abc import PGresult

ROW_HEADER = 7  # 'D', int32 length, int16 number of fields
FIELD_HEADER = 4  # int32 length of each value (-1 = NULL)
COLUMN_HEADER = 19  # per column of the row description, plus its name
RESULT_OVERHEAD = 30  # row description header, command tag, ready for query


def result_size(res: PGresult) -> tuple[int, int]:
    """(rows, bytes) of one result as it came over the wire."""
    rows, cols = res.ntuples, res.nfields
    size = RESULT_OVERHEAD
    if cols:
        size += sum(COLUMN_HEADER + len(res.fname(c) or b"") for c in range(cols))
        size += rows * (ROW_HEADER + FIELD_HEADER * cols)
        value = res.get_value
        size += sum(len(value(r, c) or b"") for r in range(rows) for c in range(cols))
    return rows, size


@dataclass
class Usage:
    queries: int = 0
    rows: int = 0
    bytes: int = 0


@dataclass
class Meter:
    """Counts per caller, e.g. `db.load_legs` or `runner.plan_input`."""

    by_caller: dict[str, Usage] = field(default_factory=dict)

    def add(self, caller: str, rows: int, size: int) -> None:
        u = self.by_caller.setdefault(caller, Usage())
        u.queries += 1
        u.rows += rows
        u.bytes += size

    @property
    def total(self) -> int:
        return sum(u.bytes for u in self.by_caller.values())

    @property
    def queries(self) -> int:
        return sum(u.queries for u in self.by_caller.values())

    def top(self, n: int = 8) -> list[tuple[str, Usage]]:
        return sorted(self.by_caller.items(), key=lambda kv: -kv[1].bytes)[:n]

    def since(self, before: Meter) -> Meter:
        """What was added after `before` (a copy taken earlier)."""
        out = Meter()
        for name, u in self.by_caller.items():
            b = before.by_caller.get(name, Usage())
            if u.queries > b.queries:
                out.by_caller[name] = Usage(u.queries - b.queries, u.rows - b.rows, u.bytes - b.bytes)
        return out

    def copy(self) -> Meter:
        return Meter({k: Usage(u.queries, u.rows, u.bytes) for k, u in self.by_caller.items()})

    def summary(self, n: int = 6) -> str:
        """'412 kB in 85 queries: db.load_legs 300 kB (2100 rows), ...'"""
        parts = [f"{name} {human(u.bytes)} ({u.rows} rows)" for name, u in self.top(n)]
        return f"{human(self.total)} in {self.queries} queries" + (": " + ", ".join(parts) if parts else "")


def human(size: float) -> str:
    for unit in ("B", "kB", "MB"):
        if size < 1000:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.2f} GB"


def caller() -> str:
    """The innermost function of this package that asked, as module.function."""
    frame = sys._getframe(2)
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module.startswith("flight_tracker.") and module != __name__:
            return f"{module.rsplit('.', 1)[-1]}.{frame.f_code.co_name}"
        frame = frame.f_back  # type: ignore[assignment]
    return "other"


class MeteredCursor(psycopg.Cursor[Any]):
    def execute(self, query: Any, params: Any = None, *, prepare: bool | None = None, binary: bool | None = None) -> Self:
        super().execute(query, params, prepare=prepare, binary=binary)
        meter = getattr(self.connection, "meter", None)
        if meter is not None and self.pgresult is not None:
            meter.add(caller(), *result_size(self.pgresult))
        return self


class MeteredConnection(psycopg.Connection[Any]):
    meter: Meter
