"""Long-running loop for a machine that is on now and then (docs/DEPLOY-WORKER.md).

It shares the task queue with the GitHub runs: leases and per-source locks in Postgres keep the two
apart. Between runs there is no database connection, so that Neon can suspend.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from . import db
from .config import Env
from .runner import Runner
from .sources import FETCH_ORDER

log = logging.getLogger(__name__)
TICK_S = 30.0  # short waits against the wall clock: after a laptop wakes up the next run starts at once
RETRY_MIN = 10  # after a failed run, e.g. no network yet


@dataclass(frozen=True)
class WorkerConfig:
    name: str
    sources: tuple[str, ...]
    interval_min: int
    run_on_start: bool

    @classmethod
    def load(cls, environ: dict[str, str] | None = None) -> WorkerConfig:
        env = os.environ if environ is None else environ
        get = lambda key, default: (env.get(key) or "").strip() or default  # noqa: E731
        sources = tuple(s.strip().lower() for s in get("WORKER_SOURCES", "google,kiwi").split(",") if s.strip())
        unknown = sorted(set(sources) - set(FETCH_ORDER))
        if unknown:
            raise SystemExit(f"WORKER_SOURCES: unknown {', '.join(unknown)} (known: {', '.join(FETCH_ORDER)})")
        interval = get("WORKER_INTERVAL_MIN", "90")
        if not interval.isdigit() or int(interval) < 15:
            raise SystemExit("WORKER_INTERVAL_MIN: a whole number of at least 15 minutes")
        name = get("WORKER_NAME", "laptop")
        if name in ("github", "local"):
            raise SystemExit("WORKER_NAME: 'github' and 'local' are taken")
        return cls(name, sources, int(interval), get("WORKER_RUN_ON_START", "true").lower() in ("1", "true", "yes", "on"))


class Worker:
    def __init__(
        self,
        config: WorkerConfig,
        env: Env,
        *,
        stop: threading.Event | None = None,
        clock: Callable[[], float] = time.time,
        max_runs: int | None = None,
        runner_options: dict[str, Any] | None = None,
    ) -> None:
        self.config = config
        self.env = replace(env, worker=config.name, trigger="worker")
        self.stop = stop or threading.Event()
        self.clock = clock
        self.max_runs = max_runs  # tests and --once
        self.runner_options = runner_options or {}
        self.runs = 0

    def install_signals(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop.set())

    def loop(self) -> None:
        c = self.config
        log.info("worker %s: %s every %d min", c.name, ", ".join(c.sources), c.interval_min)
        due = self.clock() if c.run_on_start else self.clock() + c.interval_min * 60
        while not self.stop.is_set():
            if self.clock() < due:
                self.stop.wait(min(TICK_S, max(0.0, due - self.clock())))
                continue
            ok = self.run_once()
            self.runs += 1
            if self.max_runs is not None and self.runs >= self.max_runs:
                break
            due = self.clock() + (c.interval_min if ok else min(RETRY_MIN, c.interval_min)) * 60
        log.info("worker stopped")

    def run_once(self) -> bool:
        """Never raises: the next run gets a fresh connection."""
        try:
            with db.connect(self.env.database_url) as conn:
                runner = Runner(
                    conn, self.env, only=self.config.sources, interval_min=self.config.interval_min, should_stop=self.stop.is_set, **self.runner_options
                )  # fmt: skip
                result = runner.run("fetch")
            for name, s in result.stats.items():
                log.info("%s: %s, tasks %d/%d, fares %d (%d changed) %s", name, s.status, s.done, s.due, s.seen, s.changed, s.last_error)
            log.info("%d messages sent %s", result.alerts_sent, "; ".join(result.notes))
        except db.DatabaseUnavailable as exc:
            log.warning("%s", exc)
            return False
        except Exception:
            log.exception("run failed")
            return False
        return True
