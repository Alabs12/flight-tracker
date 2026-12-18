"""Long-running loop for a machine that is on now and then (docs/DEPLOY-WORKER.md).

It shares the task queue with the GitHub runs: leases and per-source locks in Postgres keep the two
apart. Between runs there is no database connection, so that Neon can suspend. A source that was busy
elsewhere or throttled is tried again before the next regular run; a regular run replaces open retries.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

import psycopg

from . import db
from .config import Env
from .runner import Runner, RunResult
from .sources import FETCH_ORDER

log = logging.getLogger(__name__)
TICK_S = 30.0  # short waits against the wall clock: after a laptop wakes up the next run starts at once
RETRY_MIN = 10  # after a failed run, e.g. no network yet
BUSY_RETRY_MIN = 5  # a source was busy in another run: look again this often ...
BUSY_ATTEMPTS = 6  # ... for 30 minutes
THROTTLED_RETRY_MIN = 20  # a source asked us to slow down: one more try


@dataclass
class Retry:
    """One source to be run again before the next regular run."""

    source: str
    at: float
    attempts: int = 0  # lock found taken (or database unreachable)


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
        self.runs = 0  # regular ones; retries are extra
        self.retries: dict[str, Retry] = {}
        self.throttle_retried: set[str] = set()  # since the last regular run

    def install_signals(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop.set())

    def loop(self) -> None:
        c = self.config
        log.info("worker %s: %s every %d min", c.name, ", ".join(c.sources), c.interval_min)
        due = self.clock() if c.run_on_start else self.clock() + c.interval_min * 60
        while not self.stop.is_set():
            if self.clock() >= due:
                if self.retries:
                    log.info("retry: %s now part of the regular run", ", ".join(self.retries))
                self.retries.clear()
                self.throttle_retried.clear()
                result = self.run_once()
                self.runs += 1
                if self.max_runs is not None and self.runs >= self.max_runs:
                    break
                due = self.clock() + (c.interval_min if result else min(RETRY_MIN, c.interval_min)) * 60
                if result:
                    self._schedule(result)
                continue
            ready = [r for r in self.retries.values() if r.at <= self.clock()]
            if ready:
                self._retry(ready)
                continue
            wake = min([due, *(r.at for r in self.retries.values())])
            self.stop.wait(min(TICK_S, max(0.0, wake - self.clock())))
        log.info("worker stopped")

    # --- retries between two regular runs ----------------------------------------------------------

    def _schedule(self, result: RunResult) -> None:
        for name in result.busy:
            self._again_if_busy(self.retries.get(name) or Retry(name, 0.0))
        for name in result.throttled:
            if name in self.throttle_retried:
                log.info("retry %s: throttled again, waiting for the next regular run", name)
                continue
            self.throttle_retried.add(name)
            self.retries[name] = Retry(name, self.clock() + THROTTLED_RETRY_MIN * 60)
            log.info("retry %s: throttled, one more try in %d min", name, THROTTLED_RETRY_MIN)

    def _again_if_busy(self, retry: Retry) -> None:
        if retry.attempts >= BUSY_ATTEMPTS:
            self.retries.pop(retry.source, None)
            log.info("retry %s: gave up after %d min, waiting for the next regular run", retry.source, BUSY_ATTEMPTS * BUSY_RETRY_MIN)
            return
        retry.at = self.clock() + BUSY_RETRY_MIN * 60
        self.retries[retry.source] = retry
        log.info("retry %s: busy, attempt %d of %d in %d min", retry.source, retry.attempts + 1, BUSY_ATTEMPTS, BUSY_RETRY_MIN)

    def _retry(self, ready: list[Retry]) -> None:
        free = self._free([r.source for r in ready])
        for r in ready:
            r.attempts += 1
            if r.source not in free:
                self._again_if_busy(r)
        go = [r.source for r in ready if r.source in free]
        if not go or self.stop.is_set():
            return
        log.info("retry %s: running now", ", ".join(go))
        result = self.run_once(go, retry=True)
        # Taken by another run in the meantime: counts as a busy attempt, so the entry stays. Anything else is settled.
        for name in go:
            if result is None or name not in result.busy:
                self.retries.pop(name, None)
        if result is not None:
            self._schedule(result)

    def _free(self, names: Sequence[str]) -> set[str]:
        """Only looks at the locks: a whole run for a source that is still busy would be wasted. The run locks again itself."""
        free = set()
        try:
            with db.connect(self.env.database_url) as conn:
                for name in names:
                    if db.try_lock(conn, f"source:{name}"):
                        db.unlock(conn, f"source:{name}")
                        free.add(name)
        except (db.DatabaseUnavailable, psycopg.Error) as exc:
            log.warning("retry %s: %s", ", ".join(names), exc)
            return set()
        return free

    def run_once(self, sources: Sequence[str] | None = None, *, retry: bool = False) -> RunResult | None:
        """Never raises: the next run gets a fresh connection. None = failed. A retry rebuilds only the trips its
        own prices changed (docs/DECISIONS.md 77)."""
        try:
            with db.connect(self.env.database_url) as conn:
                runner = Runner(
                    conn, self.env, only=sources or self.config.sources, announce=self.config.sources, interval_min=self.config.interval_min,
                    should_stop=self.stop.is_set, retry=retry, **self.runner_options,
                )  # fmt: skip
                result = runner.run("fetch")
            for name, s in result.stats.items():
                log.info("%s: %s, tasks %d/%d, fares %d (%d changed) %s", name, s.status, s.done, s.due, s.seen, s.changed, s.last_error)
            log.info("%d messages sent %s", result.alerts_sent, "; ".join(result.notes))
            log.info("database egress: %s", result.egress.summary())
            return result
        except db.DatabaseUnavailable as exc:
            log.warning("%s", exc)
        except Exception:
            log.exception("run failed")
        return None
