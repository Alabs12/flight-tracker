"""Decides what to fetch now: tiered freshness (PLAN §7), only useful days, cheap routes first."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal

from .config import AppConfig
from .models import OriginTimes, Route, Watch
from .sources.base import month_end, months_between
from .sources.google_flights import hour_filter
from .vacation import is_working_day, weekday_holidays

Kind = Literal[
    "kiwi_tunisia", "kiwi_out", "kiwi_back", "kiwi_sweep", "kiwi_detail", "tunisair_month", "volotea_pair", "google_calendar", "google_connecting", "ryanair_month", "ryanair_day", "ryanair_returns", "ryanair_hub", "wizz_pair", "discover",
]  # fmt: skip

# Lower number = fetched earlier in the run.
# Inside one class the most overdue task wins, so nothing starves when a run is too short for everything.
P_DISCOVER, P_TUNISIA, P_DETAIL, P_WORLD, P_TUNISIA_CHEAP, P_TUNISIA_CANDIDATE, P_CONNECTING, P_EXPLORE = 0, 10, 14, 16, 20, 25, 28, 30
NEVER_FETCHED = {1: 1000.0, 2: 8.0, 3: 4.0}  # near dates at once, far dates slip in between refreshes
CHEAP_ONLY_SLOWDOWN = 2.0
EMPTY_SLOWDOWN = 2.0  # later dates whose last answer was empty (season not published yet)


@dataclass
class Task:
    key: str
    source: str
    kind: Kind
    args: dict[str, Any]
    interval_h: float
    priority: int
    tier: int = 1
    overdue: float = field(default=0.0, compare=False)

    @property
    def order(self) -> date:
        """Nearest travel date first, so that the first runs complete whole weekends."""
        a = self.args
        return a.get("day") or a.get("date_from") or a.get("out_from") or date.min


@dataclass(frozen=True)
class Window:
    start: date
    end: date
    tier: int
    index: int


def tier_of(offset_days: int, config: AppConfig) -> int:
    if offset_days <= config.tier1_days:
        return 1
    return 2 if offset_days <= config.tier2_days else 3


def tier_hours(tier: int, config: AppConfig) -> float:
    return {1: config.tier1_hours, 2: config.tier2_hours, 3: config.tier3_hours}[tier]


def rolling_windows(today: date, config: AppConfig, days: int | None = None) -> list[Window]:
    """With 31 days: [0..30] [31..60] [61..90] ...: never crosses a tier border."""
    size = (days or config.google_window_days) - 1
    out: list[Window] = []
    start = 0
    while start <= config.horizon_days:
        border = next((b for b in (config.tier1_days, config.tier2_days, config.horizon_days) if start <= b), config.horizon_days)
        end = min(start + (size if start == 0 else size - 1), border)
        out.append(Window(today + timedelta(days=start), today + timedelta(days=end), tier_of(start, config), len(out)))
        start = end + 1
    return out


def month_windows(today: date, config: AppConfig) -> list[Window]:
    out = []
    for i, first in enumerate(months_between(today, today + timedelta(days=config.horizon_days))):
        start, end = max(first, today), min(month_end(first), today + timedelta(days=config.horizon_days))
        out.append(Window(start, end, tier_of((start - today).days, config), i))
    return out


@dataclass
class Needs:
    """What the active watches need, merged."""

    tunisia_origins: set[str] = field(default_factory=set)
    tunisia_dests: set[str] = field(default_factory=set)
    cheap_only_origins: set[str] = field(default_factory=set)
    explore_origins: set[str] = field(default_factory=set)
    explore_dests: set[str] | None = field(default_factory=set)  # None = anywhere
    out_slots: dict[int, set[str]] = field(default_factory=dict)  # weekday -> {'after_work', 'half_day', 'any'}
    ret_dows: set[int] = field(default_factory=set)
    max_price: Decimal = Decimal(0)
    hubs_wanted: bool = False
    interesting: set[str] = field(default_factory=set)
    worlds: list[Watch] = field(default_factory=list)

    @classmethod
    def from_watches(cls, watches: Iterable[Watch], core: set[str]) -> Needs:
        n = cls()
        for w in watches:
            if not w.active:
                continue
            if w.mode == "world":
                n.worlds.append(w)
                continue
            if w.mode == "tunisia":
                n.tunisia_origins |= set(w.origins)
                n.tunisia_dests |= set(w.dests or [])
                continue
            n.explore_origins |= set(w.origins)
            if w.dests is None:
                n.explore_dests = None
            elif n.explore_dests is not None:
                n.explore_dests |= set(w.dests)
            for p in w.enabled_patterns():
                for dow in p.out_dow or range(1, 8):
                    n.out_slots.setdefault(dow, set()).add(p.depart)
                n.ret_dows |= set(p.ret_dow or range(1, 8))
            n.max_price = max(n.max_price, w.max_price_eur)
            n.hubs_wanted |= w.max_stops > 0
            if w.max_stops > 0:
                n.interesting |= set(w.interesting_dests)
        n.cheap_only_origins = n.tunisia_origins - core
        return n

    @property
    def every_day(self) -> bool:
        """Custom patterns: month calendars are cheaper than single-day searches."""
        return len(self.out_slots) > 4 or len(self.ret_dows) > 4

    def wants(self, iata: str) -> bool:
        return self.explore_dests is None or iata in self.explore_dests


@dataclass
class PlanInput:
    today: date
    now: datetime
    config: AppConfig
    watches: list[Watch]
    routes: list[Route]
    origin_times: dict[str, OriginTimes]
    core_origins: set[str]
    cheapest: dict[tuple[str, str], Decimal] = field(default_factory=dict)  # direct
    connecting: dict[tuple[str, str], Decimal] = field(default_factory=dict)  # with stops
    state: dict[str, dict[str, Any]] = field(default_factory=dict)
    leads: list[dict[str, Any]] = field(default_factory=list)  # sweep finds whose flights should be looked up
    world_dests: dict[str, list[str]] = field(default_factory=dict)  # 'mid' / 'far': airports asked for by name


def out_hours(origin: str, needs: Needs, times: dict[str, OriginTimes]) -> set[int | None]:
    """Departure-hour filters needed for outbound calendars from this origin."""
    slots = set().union(*needs.out_slots.values()) if needs.out_slots else set()
    t = times.get(origin)
    hours: set[int | None] = set()
    for slot in slots:
        if slot == "any" or t is None:
            hours.add(None)
        else:
            hours.add(hour_filter(t.after_work if slot == "after_work" else t.half_day))
    return hours


def build_tasks(inp: PlanInput) -> list[Task]:
    """All tasks, due or not."""
    needs = Needs.from_watches(inp.watches, inp.core_origins)
    tasks = [
        *_discover(inp, needs), *_kiwi(inp, needs), *_world(inp, needs), *_tunisair(inp, needs), *_volotea(inp, needs),
        *_google(inp, needs), *_ryanair(inp, needs), *_wizz(inp, needs),
    ]  # fmt: skip
    unique: dict[str, Task] = {}
    for task in tasks:
        if task.source in inp.config.disabled_sources:
            continue
        known = unique.get(task.key)
        if known is None or task.priority < known.priority:
            unique[task.key] = task
    return list(unique.values())


def due_tasks(inp: PlanInput, tasks: list[Task] | None = None) -> list[Task]:
    """Due tasks in fetch order: priority class, then the most overdue ones."""
    due = []
    for task in tasks if tasks is not None else build_tasks(inp):
        row = inp.state.get(task.key)
        last = row["last_ok_at"] if row else None
        if row is None or last is None:
            task.overdue = NEVER_FETCHED[task.tier] / (1 + (row["fails"] if row else 0))  # repeated failures sink
        else:
            slow = EMPTY_SLOWDOWN if task.tier > 1 and row.get("last_count") == 0 else 1.0
            task.overdue = (inp.now - last).total_seconds() / 3600 / (task.interval_h * slow)
            if task.overdue < 1:
                continue
        due.append(task)
    due.sort(key=lambda t: (t.priority, -t.overdue, t.order, t.key))
    # A few sweeps per run: the world is spread over the day instead of blocking one run.
    sweeps = [t for t in due if t.kind == "kiwi_sweep"][inp.config.world_sweeps_per_run :]
    late = {t.key for t in sweeps}
    return [t for t in due if t.key not in late]


def _is_expensive(inp: PlanInput, a: str, b: str, limit: Decimal) -> bool:
    out, back = inp.cheapest.get((a, b)), inp.cheapest.get((b, a))
    return out is not None and back is not None and out + back > limit * Decimal(str(inp.config.expensive_route_factor))


def _discover(inp: PlanInput, needs: Needs) -> list[Task]:
    origins = needs.explore_origins | needs.tunisia_origins
    return [
        Task(f"discover:{s}:{o}", s, "discover", {"origin": o}, 24 * 7, P_DISCOVER) for s in ("ryanair", "wizz", "volotea") for o in sorted(origins)
    ]


KIWI_WINDOW_DAYS = 14  # small enough that a Tunisia answer stays below Kiwi's 50 rows
KIWI_CONNECTING_DESTS = 10
VOLOTEA_HOURS = 12.0  # one file holds the whole season of a route
TUNISAIR_SLOWDOWN = 2.0  # a cached calendar, it does not change quickly


def _kiwi(inp: PlanInput, needs: Needs) -> list[Task]:
    cfg, tasks = inp.config, []
    if needs.tunisia_origins and needs.tunisia_dests:
        here, there = sorted(needs.tunisia_origins), sorted(needs.tunisia_dests)
        for w in rolling_windows(inp.today, cfg, KIWI_WINDOW_DAYS):
            for label, a, b in (("out", here, there), ("back", there, here)):
                tasks.append(
                    Task(
                        f"kiwi:tunisia:{label}:w{w.index}", "kiwi", "kiwi_tunisia",
                        {"origins": a, "dests": b, "date_from": w.start, "date_to": w.end}, tier_hours(w.tier, cfg), P_TUNISIA, w.tier,
                    )
                )  # fmt: skip
    if not needs.out_slots or not needs.explore_origins:
        return tasks

    stops = cfg.kiwi_max_stops if needs.hubs_wanted else 0
    wanted = None if needs.explore_dests is None else sorted(needs.explore_dests - needs.explore_origins)

    def ways_back(home: str, prices: dict[tuple[str, str], Decimal], limit: int) -> list[str]:
        found = {d: p for (o, d), p in prices.items() if o == home and needs.wants(d) and d not in needs.explore_origins and p < needs.max_price}
        return sorted(sorted(found, key=lambda d: (found[d], d))[:limit])

    direct = {o: ways_back(o, inp.cheapest, cfg.kiwi_return_dests) for o in needs.explore_origins}
    connecting = {o: ways_back(o, inp.connecting, KIWI_CONNECTING_DESTS) for o in needs.explore_origins} if stops else {}
    for offset in range(min(cfg.kiwi_horizon_days, cfg.horizon_days) + 1):
        day = inp.today + timedelta(days=offset)
        tier, dow = tier_of(offset, cfg), day.isoweekday()
        hours = tier_hours(tier, cfg) * cfg.kiwi_slowdown
        for o in sorted(needs.explore_origins):
            for dep_from in sorted({_threshold(s, o, day, inp.origin_times) for s in needs.out_slots.get(dow, ())}, key=lambda t: t or time()):
                label = f"{dep_from:%H%M}" if dep_from else "any"
                args = {"origin": o, "dests": wanted, "day": day, "dep_from": dep_from, "max_stops": stops, "max_price": needs.max_price}
                tasks.append(Task(f"kiwi:out:{o}:{day}:{label}", "kiwi", "kiwi_out", args, hours, P_EXPLORE, tier))
            if dow not in needs.ret_dows:
                continue
            for label, sources, max_stops in (("direct", direct[o], 0), ("stops", connecting.get(o, []), stops)):
                if sources:
                    args = {"home": o, "sources": sources, "day": day, "max_stops": max_stops, "max_price": needs.max_price}
                    tasks.append(Task(f"kiwi:back:{o}:{day}:{label}", "kiwi", "kiwi_back", args, hours, P_EXPLORE, tier))
    return tasks


SWEEP_CHUNK = 78  # Kiwi answers with at most 80 cities
DETAIL_HOURS = 20.0


def bridge_windows(today: date, days: int) -> list[tuple[date, date]]:
    """Departure windows for bridge trips: from 3 days before a weekday holiday (or a run of them, like Easter) to
    the last of them. Starts tomorrow at the earliest."""
    windows: list[tuple[date, date]] = []
    for day, _ in weekday_holidays(today + timedelta(days=1), today + timedelta(days=days)):
        if windows and (day - windows[-1][1]).days <= 4:
            windows[-1] = (windows[-1][0], day)
        else:
            windows.append((max(day - timedelta(days=3), today + timedelta(days=1)), day))
    return windows


def _world(inp: PlanInput, needs: Needs) -> list[Task]:
    cfg, tasks = inp.config, []
    monday = inp.today - timedelta(days=inp.today.weekday())
    for w in needs.worlds:
        bands = w.sorted_bands()
        for i, band in enumerate(bands):
            origins, nights = sorted(w.origins_for(band)), band.search_nights()
            # The nearest band asks for "anywhere"; that answer is full of near cities, so the others are asked by name.
            chunks: list[list[str] | None] = [None] if i == 0 else []
            named = inp.world_dests.get("far" if i == len(bands) - 1 else "mid", []) if i else []
            chunks += [named[k : k + SWEEP_CHUNK] for k in range(0, len(named), SWEEP_CHUNK)]
            if w.dests is not None:
                chunks = [sorted(w.dests)]
            label = f"{'-'.join(origins)}:{nights[0]}-{nights[1]}:{band.max_stops}"
            for week in range((cfg.horizon_days + 6) // 7):
                first = monday + timedelta(days=7 * week + (3 if band.weekend else 0))  # weekends start on Thursday
                last = monday + timedelta(days=7 * week + (5 if band.weekend else 6))
                first = max(first, inp.today + timedelta(days=1))
                if first > last or (first - inp.today).days > min(cfg.horizon_days, 365):
                    continue
                for c, dests in enumerate(chunks):
                    key = f"kiwi:sweep:{band.name}:{c}:{label}:{monday + timedelta(days=7 * week)}"
                    args = {"origins": origins, "dests": dests, "date_from": first, "date_to": last, "nights": nights, "max_stops": band.max_stops}
                    tasks.append(Task(key, "kiwi", "kiwi_sweep", args, cfg.world_sweep_hours, P_WORLD, tier_of((first - inp.today).days, cfg)))
            # Bridges: departures in the days before a weekday holiday, which the weekly windows of a weekend band miss.
            if not (cfg.bridge_search and band.penalise):
                continue
            for first, last in bridge_windows(inp.today, min(cfg.horizon_days, 365)):
                for c, dests in enumerate(chunks):
                    key = f"kiwi:sweep:{band.name}:{c}:{label}:bridge:{last}"
                    args = {"origins": origins, "dests": dests, "date_from": first, "date_to": last, "nights": nights, "max_stops": band.max_stops}
                    tasks.append(Task(key, "kiwi", "kiwi_sweep", args, cfg.world_sweep_hours, P_WORLD, tier_of((first - inp.today).days, cfg)))
    watches = {w.id: w for w in needs.worlds}
    for lead in inp.leads[: cfg.world_details_per_run]:
        watch = watches.get(lead["watch_id"])
        mine = next((b for b in watch.sorted_bands() if b.name == lead["band"]), None) if watch else None
        if watch is None or mine is None:
            continue
        nights = (lead["ret_date"] - lead["out_date"]).days
        args = {
            "origins": sorted(watch.origins_for(mine)), "dest": lead["dest"], "day": lead["out_date"], "back": lead["ret_date"],
            "nights": (max(1, nights - 2), nights),  # Kiwi counts nights at the destination, we from departure to departure
            "price": lead["total_eur"],
            "max_stops": mine.max_stops,
        }  # fmt: skip
        key = f"kiwi:detail:{lead['dest']}:{lead['out_date']}:{nights}:{round(lead['total_eur'])}"  # a new price is a new question
        tasks.append(Task(key, "kiwi", "kiwi_detail", args, DETAIL_HOURS, P_DETAIL))
    return tasks


def _tunisair(inp: PlanInput, needs: Needs) -> list[Task]:
    tasks = []
    for r in sorted((r for r in inp.routes if r.source == "tunisair"), key=lambda r: (r.origin, r.dest)):
        forward = r.origin in needs.tunisia_origins and r.dest in needs.tunisia_dests
        if not forward and not (r.dest in needs.tunisia_origins and r.origin in needs.tunisia_dests):
            continue
        candidate = r.status == "candidate"
        for w in month_windows(inp.today, inp.config)[: 4 if candidate else None]:
            tasks.append(
                Task(
                    f"tunisair:{r.origin}-{r.dest}:{w.start:%Y-%m}", "tunisair", "tunisair_month",
                    {"origin": r.origin, "dest": r.dest, "date_from": w.start, "date_to": w.end},
                    24 * 7 if candidate else tier_hours(w.tier, inp.config) * TUNISAIR_SLOWDOWN,
                    P_TUNISIA_CANDIDATE if candidate else P_TUNISIA, w.tier,
                )
            )  # fmt: skip
    return tasks


def _volotea(inp: PlanInput, needs: Needs) -> list[Task]:
    if not needs.out_slots:
        return []
    return [
        Task(
            f"volotea:{r.origin}-{r.dest}", "volotea", "volotea_pair",
            {"origin": r.origin, "dest": r.dest, "out_dows": sorted(needs.out_slots), "ret_dows": sorted(needs.ret_dows), "max_price": needs.max_price},
            VOLOTEA_HOURS, P_EXPLORE,
        )
        for r in sorted((r for r in inp.routes if r.source == "volotea"), key=lambda r: (r.origin, r.dest))
        if r.origin in needs.explore_origins and needs.wants(r.dest) and r.dest not in needs.explore_origins
    ]  # fmt: skip


def _google(inp: PlanInput, needs: Needs) -> list[Task]:
    cfg, tasks = inp.config, []
    windows = rolling_windows(inp.today, cfg)
    routes = {(r.origin, r.dest): r for r in inp.routes if r.source == "google"}

    def add(route: Route, w: Window, hour: int | None, priority: int, hours: float, dows: set[int] | None) -> None:
        slot = "day" if hour is None else f"from{hour:02d}"
        tasks.append(
            Task(
                key=f"google:{route.origin}-{route.dest}:{slot}:w{w.index}",
                source="google",
                kind="google_calendar",
                args={
                    "origin": route.origin, "dest": route.dest, "date_from": w.start, "date_to": w.end, "hour": hour,
                    "dows": sorted(dows) if dows else None, "carrier": route.carrier if len(route.carrier) == 2 else "",
                },
                interval_h=hours,
                priority=priority,
                tier=w.tier,
            )
        )  # fmt: skip

    for o in sorted(needs.tunisia_origins):
        cheap_only = o in needs.cheap_only_origins
        base, factor = (P_TUNISIA_CHEAP, CHEAP_ONLY_SLOWDOWN) if cheap_only else (P_TUNISIA, 1.0)
        for d in sorted(needs.tunisia_dests):
            out, back = routes.get((o, d)), routes.get((d, o))
            if out is None:
                continue
            if out.status == "candidate":  # route discovery: outbound only, slowly
                for w in windows[::2]:  # a season is longer than a month: every second window finds it
                    add(out, w, None, P_TUNISIA_CANDIDATE, 24 * 14, None)
                continue
            for w in windows:
                add(out, w, None, base, tier_hours(w.tier, cfg) * factor, None)
                if back is not None:
                    add(back, w, None, base, tier_hours(w.tier, cfg) * factor, None)

    for (o, d), out in sorted(routes.items()):
        if o not in needs.explore_origins or not needs.wants(d) or d in needs.explore_origins:
            continue
        if out.scope == "tunisia" and o in needs.tunisia_origins and d in needs.tunisia_dests:
            # Unfiltered calendar is fetched above; only the departure-time slots are missing.
            if out.status == "active":
                for hour in sorted(h for h in out_hours(o, needs, inp.origin_times) if h is not None):
                    for w in windows:
                        add(out, w, hour, P_EXPLORE, tier_hours(w.tier, cfg) * 3, set(needs.out_slots))
            continue
        back = routes.get((d, o))
        candidate = out.status == "candidate"
        priority = P_EXPLORE
        slow = cfg.expensive_route_slowdown if _is_expensive(inp, o, d, needs.max_price) else 1.0
        for w in windows if not candidate else [x for x in windows[::2] if x.tier < 3]:
            hours = 24 * 14 if candidate else tier_hours(w.tier, cfg) * slow
            for slot_hour in sorted(out_hours(o, needs, inp.origin_times), key=lambda h: -1 if h is None else h):
                add(out, w, slot_hour, priority, hours, set(needs.out_slots))
            if back is not None and not candidate:
                add(back, w, None, priority, hours, needs.ret_dows)

    for d in sorted(needs.interesting):
        for friday in _weekends(inp.today, min(cfg.tier1_days, 60)):
            for o in sorted(needs.explore_origins):
                for day, a, b in _connecting_days(friday, o, d, needs):
                    tasks.append(
                        Task(
                            f"google:c:{a}-{b}:{day}", "google", "google_connecting",
                            {"origin": a, "dest": b, "day": day, "hours": sorted(h for h in out_hours(o, needs, inp.origin_times) if h is not None) if a == o else []},
                            72, P_CONNECTING,
                        )
                    )  # fmt: skip
    return tasks


def _connecting_days(friday: date, origin: str, dest: str, needs: Needs) -> list[tuple[date, str, str]]:
    out = [(friday + timedelta(days=d - 5), origin, dest) for d in sorted(needs.out_slots) if 4 <= d <= 5]
    back = [(friday + timedelta(days=2 if d == 7 else 3), dest, origin) for d in sorted(needs.ret_dows) if d in (7, 1)]
    return out + back


def _weekends(today: date, horizon: int) -> list[date]:
    first = today + timedelta(days=(4 - today.weekday()) % 7)
    return [first + timedelta(days=7 * i) for i in range((horizon // 7) + 1) if first + timedelta(days=7 * i) <= today + timedelta(days=horizon)]


def _ryanair(inp: PlanInput, needs: Needs) -> list[Task]:
    cfg, tasks = inp.config, []
    routes = [r for r in inp.routes if r.source == "ryanair"]
    served = {r.origin for r in routes}

    def month_tasks(pairs: Iterable[tuple[str, str]], priority: int, limit: Decimal | None) -> None:
        for a, b in sorted(pairs):
            slow = cfg.expensive_route_slowdown if limit is not None and _is_expensive(inp, a, b, limit) else 1.0
            for w in month_windows(inp.today, cfg):
                tasks.append(
                    Task(
                        f"ryanair:{a}-{b}:{w.start:%Y-%m}", "ryanair", "ryanair_month",
                        {"origin": a, "dest": b, "date_from": w.start, "date_to": w.end},
                        tier_hours(w.tier, cfg) * slow, priority, w.tier,
                    )
                )  # fmt: skip

    tunisia = {
        (r.origin, r.dest)
        for r in routes
        if (r.origin in needs.tunisia_origins and r.dest in needs.tunisia_dests)
        or (r.dest in needs.tunisia_origins and r.origin in needs.tunisia_dests)
    }
    month_tasks(tunisia, P_TUNISIA, None)

    origins = sorted(needs.explore_origins & served)
    if needs.every_day:
        month_tasks(
            {
                (r.origin, r.dest)
                for r in routes
                if (r.origin in needs.explore_origins and needs.wants(r.dest)) or (r.dest in needs.explore_origins and needs.wants(r.origin))
            },
            P_EXPLORE,
            needs.max_price,
        )
    if origins and needs.out_slots:
        for offset in range(cfg.horizon_days + 1):
            day = inp.today + timedelta(days=offset)
            tier, dow = tier_of(offset, cfg), day.isoweekday()
            for o in origins:
                for slot in sorted(needs.out_slots.get(dow, ())):
                    if needs.every_day and slot == "any":
                        continue  # covered by the month calendars
                    dep_from = _threshold(slot, o, day, inp.origin_times)
                    label = f"{dep_from:%H%M}" if dep_from else "any"
                    tasks.append(
                        Task(
                            f"ryanair:day:{o}:{day}:{label}",
                            "ryanair",
                            "ryanair_day",
                            {"origin": o, "day": day, "dep_from": dep_from},
                            tier_hours(tier, cfg),
                            P_EXPLORE,
                            tier,
                        )
                    )
                if dow in needs.ret_dows and not needs.every_day:
                    tasks.append(
                        Task(f"ryanair:ret:{o}:{day}", "ryanair", "ryanair_returns", {"home": o, "day": day}, tier_hours(tier, cfg), P_EXPLORE, tier)
                    )

    if needs.hubs_wanted and needs.out_slots:
        for hub in cfg.hubs:
            for friday in _weekends(inp.today, cfg.hub_horizon_days):
                tier = tier_of((friday - inp.today).days, cfg)
                for back, label in ((friday + timedelta(days=2), "sun"), (friday + timedelta(days=3), "mon")):
                    if back.isoweekday() not in needs.ret_dows:
                        continue
                    tasks.append(
                        Task(
                            f"ryanair:hub:{hub}:{friday}:{label}", "ryanair", "ryanair_hub",
                            {"hub": hub, "out_from": friday, "out_to": friday + timedelta(days=1), "in_from": back, "in_to": back, "max_price": needs.max_price},
                            cfg.tier2_hours * (1 if tier == 1 else 3), P_EXPLORE, tier,
                        )
                    )  # fmt: skip
    return tasks


def _threshold(slot: str, origin: str, day: date, times: dict[str, OriginTimes]) -> time | None:
    if slot == "any" or not is_working_day(day) or origin not in times:
        return None
    return times[origin].after_work if slot == "after_work" else times[origin].half_day


def _wizz(inp: PlanInput, needs: Needs) -> list[Task]:
    cfg, tasks = inp.config, []
    for r in sorted((r for r in inp.routes if r.source == "wizz"), key=lambda r: (r.origin, r.dest)):
        tunisia = r.origin in needs.tunisia_origins and r.dest in needs.tunisia_dests
        explore = r.origin in needs.explore_origins and needs.wants(r.dest) and bool(needs.out_slots)
        if not tunisia and not explore:
            continue
        slow = 1.0 if tunisia or not _is_expensive(inp, r.origin, r.dest, needs.max_price) else cfg.expensive_route_slowdown
        for w in month_windows(inp.today, cfg):
            tasks.append(
                Task(
                    f"wizz:{r.origin}-{r.dest}:{w.start:%Y-%m}", "wizz", "wizz_pair",
                    {
                        "origin": r.origin, "dest": r.dest, "date_from": w.start, "date_to": w.end,
                        "out_dows": None if tunisia else sorted(needs.out_slots), "ret_dows": None if tunisia else sorted(needs.ret_dows),
                    },
                    tier_hours(w.tier, cfg) * slow, P_TUNISIA if tunisia else P_EXPLORE, w.tier,
                )
            )  # fmt: skip
    return tasks
