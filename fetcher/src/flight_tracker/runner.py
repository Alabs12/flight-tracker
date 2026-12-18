"""One fetch run: plan -> fetch within the time budget -> build trips -> alert -> log."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import psycopg

from . import db
from .alerts import Pick, Taste, choose
from .config import AppConfig, Env
from .deals import Engine
from .egress import Meter, human
from .fx import Fx, fetch_ecb
from .geo import distance_km
from .http import BudgetExceeded, NotServed, PoliteClient, SourceError
from .models import AirportInfo, Watch
from .planner import P_TUNISIA, P_TUNISIA_CANDIDATE, P_TUNISIA_CHEAP, PlanInput, Task, build_tasks, due_tasks, out_hours
from .planner import Needs as PlanNeeds
from .sources import FETCH_ORDER, build_sources
from .sources.base import Source
from .sources.google_flights import GoogleFlightsSource
from .sources.kiwi import KiwiSource
from .sources.ryanair import RyanairSource
from .sources.tunisair import TunisairSource
from .sources.volotea import VoloteaSource
from .sources.wizz import WizzSource
from .telegram import Telegram, TelegramError, format_pick, pick_buttons
from .tips import FEEDS, NAMES, Gazetteer, Item, parse_feed, tips
from .trips import EngineContext, Trip, build_trips, rate_trips
from .world import BUNDLE_SLACK, MAX_TRIPS, build_world

log = logging.getLogger(__name__)
BERLIN = ZoneInfo("Europe/Berlin")
DETAIL_RESERVE_S = 60  # kept free inside the budget for Google detail pages
LEASE_BATCH = 5
RESULTS_LOCK_S = 180
LEADS = 40
TICKETS_PER_LEAD = 3
TUNISIA_TASKS = frozenset({P_TUNISIA, P_TUNISIA_CHEAP, P_TUNISIA_CANDIDATE})  # all that is fetched near the transfer limit


@dataclass
class SourceStats:
    due: int = 0
    done: int = 0
    failed: int = 0
    seen: int = 0
    changed: int = 0
    last_error: str = ""
    seconds: float = 0.0
    failed_tasks: list[Task] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.done == 0 and self.failed == 0:
            return "skipped"
        if self.done == 0:
            return "failed"
        return "partial" if self.failed else "ok"


@dataclass
class RunResult:
    stats: dict[str, SourceStats] = field(default_factory=dict)
    trips: dict[int, int] = field(default_factory=dict)
    alerts_sent: int = 0
    alerts_new: int = 0
    notes: list[str] = field(default_factory=list)
    busy: list[str] = field(default_factory=list)  # sources another run was using
    throttled: list[str] = field(default_factory=list)  # sources whose circuit opened on Throttled
    egress: Meter = field(default_factory=Meter)  # what the database sent back during the run
    rebuilt: str = ""  # "all", "partial" or "" (nothing changed)


def time_slots(shares: dict[str, float], budget: float, minimum: float) -> dict[str, float]:
    """Seconds per source: its share, but at least `minimum`; what that costs is taken from the larger slots."""
    if not shares:
        return {}
    minimum = max(0.0, min(minimum, budget / len(shares)))
    whole = sum(shares.values()) or 1.0
    slots = {n: max(minimum, budget * s / whole) for n, s in shares.items()}
    above = sum(v - minimum for v in slots.values())
    excess = sum(slots.values()) - budget
    return {n: v - excess * (v - minimum) / above if above > 0 else v for n, v in slots.items()}


class Runner:
    def __init__(
        self,
        conn: db.Conn,
        env: Env,
        *,
        now: datetime | None = None,
        transport: httpx.BaseTransport | None = None,
        telegram: Telegram | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        budget: int | None = None,
        config: AppConfig | None = None,
        only: Sequence[str] | None = None,
        interval_min: int | None = None,
        announce: Sequence[str] | None = None,
        should_stop: Callable[[], bool] = lambda: False,
        retry: bool = False,
    ) -> None:
        self._meter_start = db.meter_of(conn).copy()
        self.conn = conn
        self.env = env
        self._fixed_now = now
        self.transport = transport
        self.sleep = sleep
        self.clock = clock
        self.started = clock()
        self.config = config or db.load_config(conn)
        if budget is not None:
            self.config.run_budget_seconds = budget
        self.airports: dict[str, AirportInfo] = db.load_airports(conn)
        self.telegram = telegram or (Telegram(env.telegram_bot_token) if env.telegram_bot_token else None)
        self.result = RunResult()
        self.group = uuid.uuid4()
        self.owner = f"{env.worker}:{self.group}"  # of task leases
        self.interval_min = interval_min
        self.should_stop = should_stop
        self.names = [n for n in FETCH_ORDER if (only is None or n in only) and n not in self.config.disabled_sources]
        # What Health shows for this worker: a retry of one source must not look like a worker with one source.
        self.announced = self.names if announce is None else [n for n in FETCH_ORDER if n in announce and n not in self.config.disabled_sources]
        self._plan: PlanInput | None = None
        self.retry = retry  # a worker retry between regular runs: never rebuilds everything
        self.kind = "fetch"
        self.level = "all"  # "tunisia" near the transfer limit (only Tunisia is fetched and rebuilt)
        self._airports_stale = False  # a sweep or a discovery added airports
        self._from_store = False
        self._rebuilt_trips = False  # by any results step of this run

    @property
    def now(self) -> datetime:
        """Frozen in tests (`--now`), otherwise the real time."""
        return self._fixed_now or datetime.now(ZoneInfo("UTC"))

    @property
    def today(self) -> date:
        return self.now.astimezone(BERLIN).date()

    def elapsed(self) -> float:
        return self.clock() - self.started

    # --- whole run -------------------------------------------------------------------------------

    def run(self, kind: str = "fetch") -> RunResult:
        self.kind = kind
        total_id = db.start_run(self.conn, self.group, kind, self.env.trigger, "total", self.now, self.env.worker)
        self._heartbeat()
        requests = errors = 0
        try:
            if kind == "fetch" and (self._neon_says_stop() or self._egress_says_stop()):
                self._close_run(total_id, "skipped", notes="; ".join(self.result.notes)[:400])
                self._heartbeat("skipped")
                return self.result
            if kind == "fetch":
                if self.level == "all":
                    self._read_tips()
                sources = build_sources(self.config, self.airports, self._fx(), transport=self.transport, sleep=self.sleep)
                try:
                    self._fetch_all(sources)
                    # Before the detail pages: their targets come from trips rated with today's medians.
                    db.refresh_routes_from_fares(self.conn, self.now)
                    db.snapshot_medians(self.conn, self.now)
                    db.drop_past_offers(self.conn, self.now)
                    db.snapshot_offers(self.conn, self.now)
                    if "google" in self.result.stats:
                        self._enrich(sources["google"])
                finally:
                    with suppress(psycopg.OperationalError):
                        db.release_leases(self.conn, self.owner)
                    for name in self.names:
                        stats = self.result.stats.get(name, SourceStats())
                        requests += sources[name].requests
                        errors += stats.failed
                        run_id = db.start_run(self.conn, self.group, kind, self.env.trigger, name, self.now, self.env.worker)
                        db.finish_run(
                            self.conn, run_id, stats.status, stats.seconds, requests=sources[name].requests, errors=stats.failed,
                            tasks_done=stats.done, tasks_due=stats.due, fares_seen=stats.seen, fares_changed=stats.changed,
                            notes=stats.last_error[:400],
                        )  # fmt: skip
                    for source in sources.values():
                        source.close()
                self._health()
            self._results()
        except Exception as exc:
            with suppress(psycopg.Error):
                self._close_run(total_id, "failed", requests=requests, errors=errors + 1, notes=f"{type(exc).__name__}: {exc}"[:400])
                self._heartbeat("failed")
            raise
        every = self.result.stats.values()
        if any(s.status == "failed" for s in every) and not any(s.done for s in every):
            status = "failed"
        else:
            status = "partial" if any(s.failed for s in every) else "ok"
        self._close_run(
            total_id, status, requests=requests, errors=errors,
            tasks_done=sum(s.done for s in every), tasks_due=sum(s.due for s in every), fares_seen=sum(s.seen for s in every),
            fares_changed=sum(s.changed for s in every), alerts=self.result.alerts_sent, notes="; ".join(self.result.notes)[:400],
        )  # fmt: skip
        self._heartbeat(status)
        return self.result

    def _close_run(self, run_id: int, status: str, **fields: object) -> None:
        """Finishes the run's row with what the database sent back, and adds that to the month (egress.py)."""
        used = db.meter_of(self.conn).since(self._meter_start)
        self.result.egress = used
        db.finish_run(self.conn, run_id, status, self.elapsed(), egress_bytes=used.total, **fields)
        db.add_egress(self.conn, self.now, used.total, used.queries)
        log.info("database egress: %s", used.summary())

    def _heartbeat(self, status: str | None = None) -> None:
        kind = self.env.worker if self.env.worker in ("github", "local") else "worker"
        db.heartbeat(self.conn, self.env.worker, kind, self.announced, self.interval_min, self.now, status)

    def _neon_says_stop(self) -> bool:
        """Neon's free plan switches the database off when its compute hours are gone; stop before that."""
        c = self.config
        if c.neon_cu_hours <= 0:
            return False
        used, projected = db.neon_estimate(self.conn, c, self.now)
        over = c.neon_guard and projected >= c.neon_cu_hours * c.neon_skip_pct / 100
        event = db.update_source_health(self.conn, "neon", not over, f"projected {projected:.0f} of {c.neon_cu_hours:.0f} CU-hours", self.now, 1)
        if event:
            text = (
                f"🗄 Neon: about {projected:.0f} of {c.neon_cu_hours:.0f} CU-hours this month at the current pace ({used:.0f} used). "
                "Runs are skipped until the estimate falls."
                if event == "down"
                else "🟢 Neon estimate is fine again, runs continue."
            )
            if self._notify_owner(text):
                db.set_health_alerted(self.conn, "neon", event == "down")
        if over:
            self.result.notes.append(f"skipped: Neon estimate {projected:.0f} of {c.neon_cu_hours:.0f} CU-hours")
            log.warning(self.result.notes[-1])
        return over

    def _egress_says_stop(self) -> bool:
        """Neon's free plan suspends the database when its network transfer is used up. Near the limit only Tunisia is
        fetched, rebuilt and reported; just below it runs are skipped."""
        c = self.config
        if c.neon_transfer_gb <= 0:
            return False
        used, projected = db.egress_estimate(self.conn, self.now)
        pct = 100 * projected / (c.neon_transfer_gb * 1e9)
        if c.egress_guard and pct >= c.egress_skip_pct:
            self.level = "stop"
        elif c.egress_guard and pct >= c.egress_tunisia_pct:
            self.level = "tunisia"
        where = f"projected {human(projected)} of {c.neon_transfer_gb:g} GB"
        event = db.update_source_health(self.conn, "egress", self.level == "all", where, self.now, 1)
        if event:
            text = (
                f"📶 Neon transfer: about {human(projected)} of {c.neon_transfer_gb:g} GB this month at the current pace ({human(used)} used). "
                f"Above {c.egress_tunisia_pct} % only Tunisia is fetched, above {c.egress_skip_pct} % runs are skipped, until the estimate falls."
                if event == "down"
                else "🟢 Neon transfer estimate is fine again, everything is fetched."
            )
            if self._notify_owner(text):
                db.set_health_alerted(self.conn, "egress", event == "down")
        if self.level != "all":
            self.result.notes.append(f"{'skipped' if self.level == 'stop' else 'Tunisia only'}: transfer estimate {pct:.0f} % ({where})")
            log.warning(self.result.notes[-1])
        return self.level == "stop"

    def _fx(self) -> Fx:
        rates, updated = db.load_fx(self.conn)
        if updated is None or self.now - updated > timedelta(hours=20):
            fresh = fetch_ecb(self.transport)
            if fresh:
                db.save_fx(self.conn, fresh, self.now)
                rates = fresh
        return Fx(rates)

    # --- fetching --------------------------------------------------------------------------------

    def plan_input(self, fresh: bool = False) -> PlanInput:
        """Loaded once per run and again after a discovery: it is the largest read from the database."""
        if self._plan is None or fresh:
            core = {r["iata"] for r in self.conn.execute("SELECT iata FROM airports WHERE origin_group = 'core'")}
            direct, connecting = db.cheapest_by_route(self.conn, self.today)
            self._plan = PlanInput(
                today=self.today, now=self.now, config=self.config, watches=db.load_watches(self.conn), routes=db.load_routes(self.conn),
                origin_times=db.load_origin_times(self.conn), core_origins=core, cheapest=direct, connecting=connecting,
                leads=db.load_leads(self.conn, self.now, LEADS, self.config.bridge_boost),
                world_dests=db.load_world_dests(self.conn, self.now, self.config.tip_days, self.config.tip_max, self.config.unusual_min_km),
            )  # fmt: skip
            # Only the state of tasks that exist now: old keys stay in the table, but never travel.
            self._plan.state = db.load_fetch_state(self.conn, [t.key for t in build_tasks(self._plan)])
        return self._plan

    def _read_tips(self) -> None:
        """Deal sites, each at most every `tip_hours`: the far places they name are swept by name for a while (tips.py).
        A failing site is noted and tried again next run; it never stops the run."""
        feeds = [f for f in self.config.tip_feeds if f in FEEDS]
        state = db.load_fetch_state(self.conn, [f"tips:{f}" for f in feeds])
        due = [
            f
            for f in feeds
            if (ok := state.get(f"tips:{f}", {}).get("last_ok_at")) is None or self.now - ok >= timedelta(hours=self.config.tip_hours)
        ]
        if not due:
            return
        main = {i for names in db.load_world_dests(self.conn, self.now, 0, 0).values() for i in names}
        gazetteer = Gazetteer.build(self.airports, main)
        http = PoliteClient(pacing=(1.0, 3.0), max_requests=len(due), retries=1, transport=self.transport, sleep=self.sleep)
        found: list[tuple[str, Item]] = []
        try:
            for feed in due:
                try:
                    response = http.request("GET", FEEDS[feed])
                    if response.status_code != 200:
                        raise SourceError(f"HTTP {response.status_code}")
                    items = parse_feed(feed, response.text)
                except Exception as exc:  # a deal site is a bonus, never a reason to fail
                    db.save_fetch_state(self.conn, f"tips:{feed}", self.now, False)
                    self.result.notes.append(f"tips from {NAMES[feed]} failed: {type(exc).__name__}")
                    log.warning("%s: %s", self.result.notes[-1], exc)
                    continue
                mine = tips(items, gazetteer)
                found += mine
                db.save_fetch_state(self.conn, f"tips:{feed}", self.now, True, len(mine))
        finally:
            http.close()
        new = db.save_tips(self.conn, found, self.now)
        far = [i for i in new if self._far(i)]
        if far:
            self.result.notes.append("tips: " + ", ".join(self.airports[i].city or i for i in far[:6]) + (" ..." if len(far) > 6 else ""))
            log.info(self.result.notes[-1])

    def _far(self, iata: str) -> bool:
        home, there = self.airports.get("BSL"), self.airports.get(iata)
        return home is not None and there is not None and distance_km(home, there) >= self.config.unusual_min_km

    def _due(self, source: str, discover: bool) -> list[Task]:
        """Near the transfer limit only Tunisia's tasks, and no discovery."""
        if discover and self.level != "all":
            return []
        return [
            t for t in due_tasks(self.plan_input())
            if t.source == source and (t.kind == "discover") == discover and (self.level == "all" or t.priority in TUNISIA_TASKS)
        ]  # fmt: skip

    @contextmanager
    def _exclusive(self, name: str) -> Iterator[bool]:
        """No two runs talk to the same source at the same time, wherever they run."""
        got = db.try_lock(self.conn, f"source:{name}")
        try:
            yield got
        finally:
            if got:
                with suppress(psycopg.OperationalError):
                    db.unlock(self.conn, f"source:{name}")

    def _fetch_all(self, sources: dict[str, Source]) -> None:
        """One source at a time. Unused time of one source goes to the next one; one that overran its
        share takes nothing from the guaranteed minimum of those behind it."""
        c = self.config
        budget = c.run_budget_seconds - DETAIL_RESERVE_S
        slots = time_slots({n: c.source_shares.get(n, 0.1) for n in self.names}, budget, c.min_source_seconds)
        floor = min([c.min_source_seconds, *slots.values()])
        planned = 0.0
        for name in self.names:
            stats = self.result.stats.setdefault(name, SourceStats())
            planned += slots[name]
            # Catching up after an overrun first eats the reserve for detail pages, then up to one minimum more.
            deadline = min(max(planned, self.elapsed() + floor), c.run_budget_seconds + floor)
            began = self.clock()
            try:
                with self._exclusive(name) as free:
                    if not free:
                        self.result.busy.append(name)
                        self.result.notes.append(f"{name} is busy in another run")
                        log.info(self.result.notes[-1])
                        continue
                    self._discover(sources[name], stats, deadline)
                    self._fetch_source(sources[name], stats, deadline)
                    if name == "google":
                        self._fallback(sources[name], stats, deadline)
            except psycopg.OperationalError:
                raise  # the database is gone (laptop asleep, Neon suspended): nothing can be stored any more
            except Exception as exc:  # one broken source never fails the run
                log.exception("source %s crashed", name)
                stats.failed += 1
                stats.last_error = f"{type(exc).__name__}: {exc}"
            if sources[name].breaker.throttled:
                self.result.throttled.append(name)
            stats.seconds = self.clock() - began  # includes the fallback pages
            log.info(
                "%s: %s, %d/%d tasks, %d failed, %d fares, %d changed, %d requests",
                name,
                stats.status,
                stats.done,
                stats.due,
                stats.failed,
                stats.seen,
                stats.changed,
                sources[name].requests,
            )

    def _discover(self, source: Source, stats: SourceStats, deadline: float) -> None:
        tasks = self._due(source.name, discover=True)
        if tasks:
            self._work(source, tasks, stats, deadline)
            self.plan_input(fresh=True)

    def _fetch_source(self, source: Source, stats: SourceStats, deadline: float) -> None:
        self._work(source, self._due(source.name, discover=False), stats, deadline)

    def _work(self, source: Source, tasks: list[Task], stats: SourceStats, deadline: float) -> None:
        stats.due += len(tasks)
        try:
            for start in range(0, len(tasks), LEASE_BATCH):
                batch = tasks[start : start + LEASE_BATCH]
                if not self._may_go_on(source, stats, deadline) or not self._work_batch(source, batch, stats, deadline):
                    return
        finally:
            with suppress(psycopg.OperationalError):
                db.release_leases(self.conn, self.owner)

    def _may_go_on(self, source: Source, stats: SourceStats, deadline: float) -> bool:
        if self.should_stop():
            return False
        if self.elapsed() >= deadline:
            log.info("%s: time share used up", source.name)
            return False
        if source.breaker.open:
            stats.last_error = stats.last_error or source.breaker.reason
            log.warning("%s: circuit open (%s)", source.name, source.breaker.reason)
            return False
        return True

    def _work_batch(self, source: Source, batch: list[Task], stats: SourceStats, deadline: float) -> bool:
        """False = stop with this source for now."""
        state = self.plan_input().state
        mine = db.lease_tasks(
            self.conn, [(t.key, (state.get(t.key) or {}).get("last_ok_at")) for t in batch], self.owner, self.now, self.config.lease_minutes
        )  # fmt: skip
        for task in batch:
            if task.key not in mine:
                stats.due -= 1  # done or in work somewhere else
                continue
            if not self._may_go_on(source, stats, deadline):
                return False
            try:
                seen, changed = self.execute(source, task)
            except BudgetExceeded:
                log.info("%s: request cap reached", source.name)
                return False
            except NotServed as exc:
                log.info("%s", exc)
                db.deactivate_route(self.conn, source.name, task.args["origin"], task.args["dest"])
                seen = changed = 0
            except SourceError as exc:
                source.breaker.error(exc)
                stats.failed += 1
                stats.failed_tasks.append(task)
                stats.last_error = f"{task.key}: {type(exc).__name__}: {exc}"
                log.warning("%s", stats.last_error)
                db.save_fetch_state(self.conn, task.key, self.now, ok=False)
                continue
            except (KeyError, ValueError, TypeError, IndexError, AttributeError) as exc:
                source.breaker.error(exc)  # the answer changed its shape
                stats.failed += 1
                stats.last_error = f"{task.key}: unexpected answer ({type(exc).__name__}: {exc})"
                log.warning("%s", stats.last_error)
                db.save_fetch_state(self.conn, task.key, self.now, ok=False)
                continue
            source.breaker.ok()
            stats.done += 1
            stats.seen += seen
            stats.changed += changed
            db.save_fetch_state(self.conn, task.key, self.now, ok=True, count=seen)
        return True

    def execute(self, source: Source, task: Task) -> tuple[int, int]:
        """Runs one task: request, retire contradicted fares, store. Returns (seen, changed)."""
        a = task.args
        if task.kind == "discover":
            found = source.discover_routes(a["origin"])
            db.save_discovery(self.conn, source.name, a["origin"], found.routes, found.stations, self.now)
            self._airports_stale |= bool(found.stations)
            return 0, 0

        if task.kind == "kiwi_sweep":
            assert isinstance(source, KiwiSource)
            sweep = source.sweep(task.key, a["origins"], a["dests"], a["date_from"], a["date_to"], a["nights"], a["max_stops"])
            for code in db.add_stations(self.conn, sweep.stations):
                log.info("new airport %s", code)
                self._airports_stale = True
            offers = [o for o in sweep.offers if o.origin in a["origins"] and o.ret_date > o.dep_date]
            return db.save_offers(self.conn, task.key, offers, self.now)

        if task.kind == "kiwi_detail":
            assert isinstance(source, KiwiSource)
            answers = source.returns(a["origins"], a["dest"], a["day"], a["day"], a["nights"], a["max_stops"])
            tickets = [p for p in answers if p[0].origin in a["origins"] and p[0].dest == a["dest"] and p[1].dest == p[0].origin]
            tickets.sort(key=lambda p: (p[1].dep_date != a["back"], p[0].price_eur + p[1].price_eur))
            tickets = tickets[:TICKETS_PER_LEAD]
            same = [p[0].price_eur + p[1].price_eur for p in tickets if p[1].dep_date == a["back"]]
            if not same or min(same) > a["price"] * BUNDLE_SLACK:
                db.drop_offer(self.conn, a["dest"], a["day"], a["back"])  # the sweep price does not exist (any more)
            db.retire_bundles(self.conn, a["dest"], a["origins"], a["day"], a["back"], [p[0].bundle for p in tickets if p[0].bundle])
            return db.upsert_fares(self.conn, [f for p in tickets for f in p], self.now)

        if task.kind in ("kiwi_tunisia", "kiwi_out", "kiwi_back"):
            assert isinstance(source, KiwiSource)
            return self._execute_kiwi(source, task)

        if task.kind == "tunisair_month":
            assert isinstance(source, TunisairSource)
            return db.upsert_fares(self.conn, source.fetch_oneway(a["origin"], a["dest"], a["date_from"], a["date_to"]), self.now)

        if task.kind == "volotea_pair":
            assert isinstance(source, VoloteaSource)
            wanted = []
            for (o, d), fares, dows in zip(
                ((a["origin"], a["dest"]), (a["dest"], a["origin"])),
                source.fetch_pair(a["origin"], a["dest"]),
                (a["out_dows"], a["ret_dows"]),
                strict=True,
            ):
                db.retire_missing(self.conn, source.name, o, d, self.today, self.today + timedelta(days=self.config.horizon_days), fares)
                wanted += [f for f in fares if f.dep_date >= self.today and f.dep_date.isoweekday() in dows and f.price_eur <= a["max_price"]]
            return db.upsert_fares(self.conn, wanted, self.now)

        if task.kind == "google_calendar":
            assert isinstance(source, GoogleFlightsSource)
            fares = source.calendar(a["origin"], a["dest"], a["date_from"], a["date_to"], dep_from_hour=a["hour"], carrier=a["carrier"])
            slot = None if a["hour"] is None else f"from{a['hour']:02d}"
            db.retire_missing(self.conn, source.name, a["origin"], a["dest"], a["date_from"], a["date_to"], fares, slot)
            if a["dows"]:
                fares = [f for f in fares if f.dep_date.isoweekday() in a["dows"]]
            return db.upsert_fares(self.conn, fares, self.now)

        if task.kind == "google_connecting":
            assert isinstance(source, GoogleFlightsSource)
            fares = source.day_page(a["origin"], a["dest"], a["day"], hours=a["hours"], max_stops=2)
            return db.upsert_fares(self.conn, fares, self.now)

        if task.kind == "wizz_pair":
            assert isinstance(source, WizzSource)
            out, back = source.fetch_pair(a["origin"], a["dest"], a["date_from"], a["date_to"])
            db.retire_missing(self.conn, source.name, a["origin"], a["dest"], a["date_from"], a["date_to"], out)
            db.retire_missing(self.conn, source.name, a["dest"], a["origin"], a["date_from"], a["date_to"], back)
            wanted = [f for f in out if not a["out_dows"] or f.dep_date.isoweekday() in a["out_dows"]]
            wanted += [f for f in back if not a["ret_dows"] or f.dep_date.isoweekday() in a["ret_dows"]]
            return db.upsert_fares(self.conn, wanted, self.now)

        assert isinstance(source, RyanairSource)
        if task.kind == "ryanair_month":
            fares = source.fetch_oneway(a["origin"], a["dest"], a["date_from"], a["date_to"])
            db.retire_missing(self.conn, source.name, a["origin"], a["dest"], a["date_from"], a["date_to"], fares)
        elif task.kind == "ryanair_day":
            fares = source.fetch_day(a["origin"], a["day"], a["dep_from"])
            db.retire_day(self.conn, source.name, a["origin"], a["day"], a["dep_from"], fares)
        elif task.kind == "ryanair_returns":
            fares = source.fetch_returns(a["home"], a["day"])
            db.retire_cheaper(self.conn, fares)
        else:
            fares = source.fetch_hub_pairs(a["hub"], a["out_from"], a["out_to"], a["in_from"], a["in_to"], a["max_price"])
        return db.upsert_fares(self.conn, fares, self.now)

    def _execute_kiwi(self, source: KiwiSource, task: Task) -> tuple[int, int]:
        a = task.args
        if task.kind == "kiwi_tunisia":
            origins, dests, first, last = a["origins"], a["dests"], a["date_from"], a["date_to"]
            answer, rules = source.search_split(origins, dests, first, last), {}
        else:
            first = last = a["day"]
            rules = {"max_stops": a["max_stops"], "max_price": a["max_price"]}
            if task.kind == "kiwi_out":
                origins, dests = [a["origin"]], a["dests"]
                rules["not_before"] = a["dep_from"]
            else:
                origins, dests = a["sources"], [a["home"]]
            answer = source.search(origins, dests, first, last, **rules)
        if answer.complete:
            db.retire_search(self.conn, source.name, origins, dests, first, last, answer.fares, **rules)
        # Kiwi answers for nearby airports of the same city as well; only what was asked for is kept.
        fares = [f for f in answer.fares if f.origin in origins and (dests is None or f.dest in dests) and first <= f.dep_date <= last]
        return db.upsert_fares(self.conn, fares, self.now)

    # --- flight details for Google legs ----------------------------------------------------------

    def _enrich(self, source: Source) -> None:
        """Fetches times and flight numbers for the Google legs of the cheapest trips."""
        if self.config.google_detail_pages <= 0 or self.should_stop():
            return
        targets = self._detail_targets()
        if not targets:
            return
        with self._exclusive("google") as free:
            if free:
                self._pages(source, targets, self.config.google_detail_pages, self.config.run_budget_seconds)

    def _fallback(self, source: Source, stats: SourceStats, deadline: float) -> None:
        """Tunisia routes whose calendar failed in this run are refreshed from result pages instead."""
        targets = self._fallback_targets(self.needs(), stats.failed_tasks, everything=source.breaker.open)
        if targets:
            self.result.notes.append("google calendar incomplete, used result pages")
            self._pages(source, targets, self.config.google_fallback_pages, deadline)

    def needs(self) -> PlanNeeds:
        inp = self.plan_input()
        return PlanNeeds.from_watches(inp.watches, inp.core_origins)

    def _pages(self, source: Source, targets: list[tuple[str, str, date]], limit: int, deadline: float) -> None:
        assert isinstance(source, GoogleFlightsSource)
        stats = self.result.stats["google"]
        began = self.clock()
        needs, times = self.needs(), db.load_origin_times(self.conn)
        # Pages come on top of the calendar cap; their own limit and the time are the hard limits.
        source.http.max_requests = source.requests + limit
        for origin, dest, day in targets[:limit]:
            if self.elapsed() >= deadline or source.page_breaker.open or self.should_stop():
                break
            hours = sorted(h for h in out_hours(origin, needs, times) if h is not None)
            stats.due += 1
            try:
                fares = source.day_page(origin, dest, day, hours=hours)
            except BudgetExceeded:
                break
            except (SourceError, KeyError, ValueError, TypeError, IndexError) as exc:
                source.page_breaker.error(exc)
                stats.failed += 1
                stats.last_error = f"page {origin}-{dest} {day}: {exc}"
                log.warning("%s", stats.last_error)
                continue
            source.page_breaker.ok()
            db.retire_missing(self.conn, source.name, origin, dest, day, day, fares)
            seen, changed = db.upsert_fares(self.conn, fares, self.now)
            stats.done += 1
            stats.seen += seen
            stats.changed += changed
        stats.seconds += self.clock() - began

    def _detail_targets(self) -> list[tuple[str, str, date]]:
        """Google legs without details, in order of the cheapest affordable trip using them. The stored trips are brought
        up to date with this run's prices first; the query runs on the server."""
        if not self._results(alert=False):
            return []
        modes = ("tunisia", "explore") if self.level == "all" else ("tunisia",)
        return db.detail_targets(self.conn, self.today, self.config.google_detail_pages, modes)

    def _fallback_targets(self, needs: PlanNeeds, failed: list[Task], *, everything: bool) -> list[tuple[str, str, date]]:
        """Least recently seen known Tunisia dates, so prices keep moving while the calendar is refused.

        Active routes without any stored fare (cold start) are sampled first: a page for a day
        without flights names the nearby operating dates.
        """
        tunisia = {"o": sorted(needs.tunisia_origins), "x": sorted(needs.tunisia_dests)}
        broken = {(t.args["origin"], t.args["dest"]) for t in failed if t.kind == "google_calendar" and t.args["date_from"] <= self.today}
        if not everything and not broken:
            return []
        empty = self.conn.execute(
            """SELECT origin, dest FROM routes r WHERE source = 'google' AND status = 'active'
                 AND ((origin = ANY(%(o)s) AND dest = ANY(%(x)s)) OR (origin = ANY(%(x)s) AND dest = ANY(%(o)s)))
                 AND NOT EXISTS (SELECT 1 FROM fares f WHERE f.source = 'google' AND f.active AND f.dep_date >= %(t)s
                                 AND (f.origin, f.dest) = (r.origin, r.dest))
               ORDER BY 1, 2""",
            {"t": self.today, **tunisia},
        ).fetchall()
        cold = [(r["origin"], r["dest"], self.today + timedelta(days=d)) for d in (17, 38) for r in empty]
        rows = self.conn.execute(
            """SELECT origin, dest, dep_date, min(last_seen) AS seen FROM fares
               WHERE source = 'google' AND stops = 0 AND dep_date BETWEEN %(t)s AND %(t)s::date + %(d)s
                 AND ((origin = ANY(%(o)s) AND dest = ANY(%(x)s)) OR (origin = ANY(%(x)s) AND dest = ANY(%(o)s)))
               GROUP BY origin, dest, dep_date ORDER BY seen, dep_date LIMIT 200""",
            {"t": self.today, "d": self.config.tier1_days, **tunisia},
        )
        known = [(r["origin"], r["dest"], r["dep_date"]) for r in rows]
        return [t for t in [*cold, *known] if everything or t[:2] in broken]

    # --- trips (docs/DECISIONS.md 77 and 78) ----------------------------------------------------------

    def _context(self) -> EngineContext:
        if self._airports_stale:
            self.airports = db.load_airports(self.conn)  # a sweep or discovery added some
            self._airports_stale = False
        return EngineContext(self.config, db.load_origin_times(self.conn), self.airports, self.today)

    def _results(self, alert: bool = True) -> bool:
        """Trips, then the message. Two runs may end together: the second waits, then sees the alerts of the first as sent.
        False: another run kept the lock too long."""
        if not db.wait_lock(self.conn, "results", RESULTS_LOCK_S):
            self.result.notes.append("trips are being rebuilt by another run")
            return False
        try:
            # Trips rebuilt before the detail pages count as well: their message is judged at the end of the run.
            self._rebuilt_trips |= self._rebuild()
            if alert and (self._rebuilt_trips or db.rebuild_state(self.conn).pending):
                self._alert(self._stored_trips())
        finally:
            with suppress(psycopg.OperationalError):
                db.unlock(self.conn, "results")
        return True

    def _rebuild(self) -> bool:
        """Rebuilds the trips of the destinations whose legs, return tickets or sweep prices changed since the last rebuild,
        whoever fetched them. Everything once a Berlin day, after watches or settings changed, and on `recompute`; never
        in a worker's retry. False: nothing changed."""
        db.merge_fares(self.conn, self.now)
        state = db.rebuild_state(self.conn)
        inputs = db.inputs_hash(self.conn)
        db.stage_inputs(self.conn, self.config, self.now)
        changed = db.changed_routes(self.conn)
        if state.full_at is None and self.retry:
            return False  # nothing built yet: left to a regular run
        tunisia_only = self.level != "all"
        # "~": the transfer guard left watches out; the next normal run rebuilds them in full.
        left_out = state.inputs.endswith("~")
        full = (
            state.full_at is None or self.kind == "recompute"
            or (not self.retry and (state.inputs.removesuffix("~") != inputs or state.full_at.astimezone(BERLIN).date() < self.today
                                    or (left_out and not tunisia_only)))
        )  # fmt: skip
        if not full and not changed:
            if "no price changed: trips kept" not in self.result.notes:  # once, also with two results steps
                self.result.notes.append("no price changed: trips kept")
                log.info(self.result.notes[-1])
            return False
        watches = [w for w in db.load_watches(self.conn) if not tunisia_only or w.mode == "tunisia"]
        if full and tunisia_only:  # everything of Tunisia, nothing else
            places: dict[int, set[str]] | None = {w.id: set(w.dests or []) for w in watches}
        else:
            places = None if full else self._places(watches, changed)
        rebuilt = self._build(watches, places)
        self.conn.execute("DELETE FROM trip_cache WHERE watch_id NOT IN (SELECT id FROM watches WHERE active)")
        db.commit_inputs(self.conn)
        complete = full and not tunisia_only
        db.save_rebuild_state(
            self.conn, full_at=self.now if full else None, inputs=inputs + ("~" if tunisia_only or (left_out and not complete) else "")
        )
        self.result.rebuilt = "all" if complete else "partial"
        return rebuilt

    def _places(self, watches: Sequence[Watch], changed: set[tuple[str, str]]) -> dict[int, set[str]]:
        """Per watch, the destinations whose trips the changed routes touch. A Tunisia watch is rebuilt whole (open-jaw
        pairs any of its airports); a changed flight to or from a hub touches every place behind it."""
        hubs = set(self.config.hubs)
        out: dict[int, set[str]] = {}
        for w in watches:
            homes = {*w.origins, *w.far_origins}
            places: set[str] = set()
            for o, d in changed:
                if (o in homes) != (d in homes):
                    places.add(d if o in homes else o)
                elif o not in homes:
                    places |= {o, d}  # e.g. hub to destination
            if w.mode == "tunisia":
                dests = set(w.dests or [])
                places = dests if places & dests else set()
            elif w.dests is not None:  # a watch of named places (Jeddah & Medina): only those
                places &= set(w.dests)
            elif w.mode == "explore" and w.max_stops > 0 and hubs:
                via = {x for o, d in changed for x in (o, d) if x in hubs and {o, d} & homes}
                if via:
                    places |= via | db.hub_neighbours(self.conn, via, homes)
            out[w.id] = places
        return out

    def _build(self, watches: Sequence[Watch], places: dict[int, set[str]] | None) -> bool:
        """Builds, rates and stores the trips of `places` (None: everything). False if no watch had anything to rebuild."""
        todo = [w for w in watches if places is None or places[w.id]]
        if not todo:
            return False
        scope = None
        if places is not None:
            links = {o for w in todo if w.mode == "explore" and w.max_stops > 0 for o in w.origins} if self.config.hubs else set()
            scope = db.Scope(
                frozenset().union(*(places[w.id] for w in todo)), frozenset(links), frozenset(self.config.hubs) if links else frozenset()
            )
        ctx = self._context()
        legs = db.load_legs(self.conn, self.config, self.now, scope, staged=True, details=False)
        world = any(w.mode == "world" for w in todo)
        bundles = db.load_bundles(self.conn, self.config, self.now, scope, staged=True, details=False) if world else []
        offers = db.load_offers(self.conn, self.now, scope, staged=True) if world else []
        homes = sorted({o for w in todo for o in (*w.origins, *w.far_origins)})
        all_legs = [*legs, *(x for pair in bundles for x in pair)]
        pairs = {(x.origin, x.dest) for x in all_legs} | {(o.origin, o.dest) for o in offers}
        distances = {}
        for a, b in pairs:
            if a in self.airports and b in self.airports:
                distances[a, b] = distances[b, a] = distance_km(self.airports[a], self.airports[b])
        stats = db.deal_stats(self.conn, homes, self.config.deal_prior, self.now, None if scope is None else scope.places)
        engine = Engine(
            prior=self.config.deal_prior, penalties=self.config.deal_penalties, stats=stats,
            countries={i: a.country_code for i, a in self.airports.items()}, distances=distances, best_minutes=ctx.best_minutes(all_legs, set(homes)),
            full_fares=self.config.deal_full_fares, full_days=self.config.deal_full_days,
            deal_pct=self.config.deal_pct, mistake_pct=self.config.mistake_pct,
        )  # fmt: skip
        for w in todo:
            mine = None if places is None else places[w.id]
            if w.mode == "world":
                trips = build_world(w, legs, bundles, offers, ctx, engine, cap=False)
            else:
                trips = rate_trips(build_trips(w, legs, ctx, cap=False), ctx, engine)
            if mine is not None:
                trips = [t for t in trips if t.out.dest in mine]
            limit = MAX_TRIPS if w.mode == "world" else self.config.max_cached_trips
            db.save_trips(self.conn, w, trips, self.now, mine, limit=limit, bridge_boost=self.config.bridge_boost)
        shown = db.shown_counts(self.conn)
        for w in todo:
            self.result.trips[w.id] = shown.get(w.id, 0)
            log.info("watch %s: %d trips%s", w.id, self.result.trips[w.id], "" if places is None else f" ({len(places[w.id])} places rebuilt)")
        return True

    def _stored_trips(self) -> list[tuple[Watch, list[Trip]]]:
        """The stored trips that could make a message, per watch (near the transfer limit: Tunisia's only)."""
        self._from_store = True
        found = db.alert_trips(self.conn, self.config, self.today)
        return [(w, found.get(w.id, [])) for w in db.load_watches(self.conn) if self.level == "all" or w.mode == "tunisia"]

    # --- alerts: exactly one message per person and run ------------------------------------------------

    def _alert(self, computed: list[tuple[Watch, list[Trip]]]) -> None:
        per_owner: dict[int, list[tuple[Watch, list[Trip]]]] = {}
        for watch, trips in computed:
            if watch.alerts_enabled:
                per_owner.setdefault(watch.owner, []).append((watch, trips))
        picks = {
            owner: choose(watches, db.alerts_of(self.conn, owner), self.config, Taste(self.airports, frozenset(db.visited_of(self.conn, owner))))
            for owner, watches in per_owner.items()
        }
        found = {owner: pick for owner, pick in picks.items() if pick is not None}
        self.result.alerts_new = len(found)
        db.save_rebuild_state(self.conn, pending=bool(found))  # there may be more: look again next run, changed or not
        if not found:
            return
        if self.telegram is None:
            self.result.notes.append("alert not sent: TELEGRAM_BOT_TOKEN missing")
            log.warning(self.result.notes[-1])
            return
        users = db.load_users(self.conn)
        for owner, pick in found.items():
            chat = self._chat_id(users.get(owner))
            if not chat:
                self.result.notes.append(f"user {owner} has no Telegram chat id")
                continue
            self._send(chat, pick)

    def _send(self, chat: str, pick: Pick) -> None:
        """Only a delivered message is remembered, with every similar trip it stands for."""
        assert self.telegram is not None
        if self._from_store:  # chosen from stored trips: the message needs the real legs
            real = db.full_trip(self.conn, pick.watch.id, pick.trip)
            if real is None:
                self.result.notes.append(f"message skipped: the legs of {pick.trip.key} are gone")
                return
            pick.trip = real
        fares = db.fares_by_id(self.conn, (x.id for x in (*pick.trip.out.legs, *pick.trip.ret.legs)))
        try:
            self.telegram.send(chat, format_pick(pick, fares, self.airports), pick_buttons(pick, fares, self.env.web_url))
        except TelegramError as exc:
            self.result.notes.append(f"telegram: {exc}")
            log.error("telegram failed: %s", exc)
            return
        rows = [(pick.watch.id, pick.trip, pick.kind, "message"), *((pick.watch.id, t, pick.kind, "summary") for t in pick.similar)]
        db.record_alerts(self.conn, rows, self.now)
        self.result.alerts_sent += 1

    def _chat_id(self, user: dict | None) -> str:
        if not user:
            return ""
        return (user["telegram_chat_id"] or "") or (self.env.telegram_chat_id if user["is_owner"] else "")

    # --- health ----------------------------------------------------------------------------------

    def _health(self) -> None:
        for name, stats in self.result.stats.items():
            if stats.status == "skipped":
                continue
            ok = stats.status != "failed"
            event = db.update_source_health(self.conn, name, ok, stats.last_error, self.now, self.config.source_fail_alert_runs)
            if event is None:
                continue
            text = (
                f"🔴 Source <b>{name}</b> failed {self.config.source_fail_alert_runs} runs in a row.\n<code>{_safe(stats.last_error)}</code>\nThe other sources keep working."
                if event == "down"
                else f"🟢 Source <b>{name}</b> works again."
            )
            if self._notify_owner(text):
                db.set_health_alerted(self.conn, name, event == "down")
        size = db.db_size_mb(self.conn)
        limit = self.config.db_limit_mb * self.config.db_warn_pct / 100
        if size > limit:
            self.result.notes.append(f"database {size:.0f} MB, above {self.config.db_warn_pct}% of {self.config.db_limit_mb} MB")

    def _notify_owner(self, html: str) -> bool:
        owner = next((u for u in db.load_users(self.conn).values() if u["is_owner"]), None)
        chat = self._chat_id(owner)
        if self.telegram is None or not chat:
            return False
        try:
            self.telegram.send(chat, html)
        except TelegramError as exc:
            log.error("telegram failed: %s", exc)
            return False
        return True


def _safe(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")[:300]
