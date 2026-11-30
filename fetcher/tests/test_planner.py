from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from conftest import NOW, ORIGIN_TIMES
from helpers import explore, tunisia

from flight_tracker.config import AppConfig
from flight_tracker.models import Pattern, Route
from flight_tracker.planner import PlanInput, build_tasks, due_tasks, month_windows, rolling_windows
from flight_tracker.sources.google_flights import MAX_WINDOW_DAYS

TODAY = date(2026, 11, 30)  # a Monday
CFG = AppConfig()


def both(a: str, b: str, source: str, **kw) -> list[Route]:
    return [Route(origin=a, dest=b, source=source, **kw), Route(origin=b, dest=a, source=source, **kw)]


ROUTES = [
    *both("BSL", "NBE", "google", scope="tunisia"), *both("STR", "TUN", "google", scope="tunisia"),
    *both("FKB", "TUN", "google", scope="tunisia", status="candidate"),
    *both("BSL", "BCN", "google", carrier="U2/VY"), *both("BSL", "LIS", "google", carrier="U2"),
    *both("BSL", "KEF", "google", carrier="U2", status="candidate"),
    *both("FKB", "STN", "ryanair", carrier="FR"), *both("BSL", "BUD", "wizz", carrier="W6"),
]  # fmt: skip


def plan(watches, **kw) -> PlanInput:
    return PlanInput(
        today=TODAY, now=NOW, config=kw.pop("config", AppConfig()), watches=watches, routes=ROUTES, origin_times=ORIGIN_TIMES,
        core_origins={"BSL", "SXB", "FKB"}, **kw,
    )  # fmt: skip


def test_windows_respect_tier_borders_and_cover_the_horizon_without_gaps():
    ws = rolling_windows(TODAY, CFG)
    assert (ws[0].start, ws[0].end, ws[0].tier) == (TODAY, TODAY + timedelta(days=30), 1)
    assert [w.tier for w in ws[:7]] == [1, 1, 2, 2, 2, 2, 3]
    assert ws[1].end == TODAY + timedelta(days=60) and ws[5].end == TODAY + timedelta(days=180) and ws[-1].end == TODAY + timedelta(days=400)
    assert [w.tier for w in rolling_windows(TODAY, AppConfig(google_window_days=61))] == [1, 2, 2, 3, 3, 3, 3]
    for a, b in pairwise(ws):
        assert b.start == a.end + timedelta(days=1)
    assert all((w.end - w.start).days < MAX_WINDOW_DAYS for w in ws)


def test_month_windows_start_today_and_never_exceed_a_month():
    ms = month_windows(TODAY, CFG)
    assert ms[0].start == TODAY and ms[-1].end == TODAY + timedelta(days=400)
    assert all((w.end - w.start).days <= 30 for w in ms)


def test_tiers_follow_the_plan():
    tasks = {t.key: t for t in build_tasks(plan([tunisia()]))}
    assert tasks["google:BSL-NBE:day:w0"].interval_h == CFG.tier1_hours < 6
    assert tasks["google:NBE-BSL:day:w2"].interval_h == CFG.tier2_hours < 24
    assert tasks["google:BSL-NBE:day:w6"].interval_h == CFG.tier3_hours < 72


def test_tunisia_core_comes_before_cheap_only_before_explore():
    keys = [t.key for t in due_tasks(plan([tunisia(), explore()])) if t.kind == "google_calendar"]
    assert keys.index("google:BSL-NBE:day:w0") < keys.index("google:STR-TUN:day:w0") < keys.index("google:BSL-BCN:from18:w0")


def test_candidates_are_probed_outbound_only_and_slowly():
    tasks = [t for t in build_tasks(plan([tunisia()])) if "FKB-TUN" in t.key or "TUN-FKB" in t.key]
    assert tasks and all(t.args["origin"] == "FKB" and t.interval_h == 24 * 14 for t in tasks)
    assert not [t for t in build_tasks(plan([explore()])) if t.key.startswith("google:KEF-BSL")]


def test_explore_google_uses_after_work_filter_out_and_plain_calendar_back():
    tasks = {t.key: t for t in build_tasks(plan([explore()]))}
    out, back = tasks["google:BSL-LIS:from18:w0"], tasks["google:LIS-BSL:day:w0"]
    assert out.args["dows"] == [4, 5] and back.args["dows"] == [1, 7] and out.args["carrier"] == "U2"
    assert tasks["google:BSL-BCN:from18:w0"].args["carrier"] == ""  # two airlines: unknown until the page says
    assert "google:BSL-LIS:day:w0" not in tasks


def test_half_day_pattern_adds_its_own_filter():
    half = Pattern(name="half", out_dow=[5], ret_dow=[7], depart="half_day")
    keys = {t.key for t in build_tasks(plan([explore(patterns=[half])]))}
    assert "google:BSL-LIS:from14:w0" in keys and "google:BSL-LIS:from18:w0" not in keys


def test_ryanair_only_asks_for_pattern_days():
    tasks = [t for t in build_tasks(plan([explore()])) if t.kind == "ryanair_day"]
    assert tasks and {t.args["day"].isoweekday() for t in tasks} == {4, 5}
    rets = [t for t in build_tasks(plan([explore()])) if t.kind == "ryanair_returns"]
    assert {t.args["day"].isoweekday() for t in rets} == {7, 1}
    good_friday = [t for t in tasks if t.args["day"] == date(2027, 3, 26)]
    assert good_friday[0].args["dep_from"] is None  # holiday: any departure is fine


def test_custom_any_day_pattern_switches_to_month_calendars():
    custom = Pattern(name="custom", depart="any", nights_min=3, nights_max=6)
    kinds = {t.kind for t in build_tasks(plan([explore(patterns=[custom])])) if t.source == "ryanair"}
    assert "ryanair_month" in kinds and "ryanair_day" not in kinds


def test_hubs_only_when_a_watch_allows_stops():
    assert not [t for t in build_tasks(plan([explore()])) if t.kind == "ryanair_hub"]
    hub = [t for t in build_tasks(plan([explore(max_stops=1)])) if t.kind == "ryanair_hub"]
    assert {t.args["hub"] for t in hub} == set(CFG.hubs)
    assert max(t.args["out_from"] for t in hub) <= TODAY + timedelta(days=CFG.hub_horizon_days)


def test_interesting_destinations_need_stops_too():
    assert not [t for t in build_tasks(plan([explore(interesting_dests=["LIS"])])) if t.kind == "google_connecting"]
    tasks = [t for t in build_tasks(plan([explore(interesting_dests=["LIS"], max_stops=1)])) if t.kind == "google_connecting"]
    assert any(t.args["origin"] == "SXB" and t.args["dest"] == "LIS" for t in tasks)


def test_expensive_routes_are_refreshed_less_often():
    cheapest = {("BSL", "BUD"): Decimal(150), ("BUD", "BSL"): Decimal(150)}
    key = "wizz:BSL-BUD:2026-12"
    normal = {t.key: t for t in build_tasks(plan([explore()]))}[key]
    slow = {t.key: t for t in build_tasks(plan([explore()], cheapest=cheapest))}[key]
    assert slow.interval_h == 3 * normal.interval_h


def test_due_logic_and_overdue_order():
    def state(hours_ago: float):
        return {"last_ok_at": NOW - timedelta(hours=hours_ago), "fails": 0}

    st = {
        "google:BSL-NBE:day:w0": state(3),
        "google:NBE-BSL:day:w0": state(5),
        "google:BSL-NBE:day:w2": state(23),
        "google:NBE-BSL:day:w2": state(20),
    }
    keys = [t.key for t in due_tasks(plan([tunisia()], state=st)) if t.kind == "google_calendar"]
    assert "google:BSL-NBE:day:w0" not in keys  # fetched 3 h ago
    assert "google:NBE-BSL:day:w0" in keys and "google:BSL-NBE:day:w2" in keys
    assert "google:NBE-BSL:day:w2" not in keys  # daily tier, 20 h ago


def test_disabled_sources_have_no_tasks():
    assert {t.source for t in build_tasks(plan([tunisia(), explore()], config=AppConfig(disabled_sources=["google"])))} == {"ryanair", "wizz"}


def test_no_active_watch_means_no_work():
    assert build_tasks(plan([])) == []


def test_config_ignores_bad_rows_and_merges_dicts():
    cfg = AppConfig.from_rows({"hubs": ["STN"], "tier1_days": "nonsense", "unknown": 1, "max_requests": {"wizz": 5}})
    assert cfg.hubs == ["STN"] and cfg.tier1_days == 60 and cfg.max_requests == {"google": 35, "ryanair": 120, "wizz": 5}


def test_nothing_starves_when_the_budget_is_too_small():
    """60 Ryanair requests per run, 4 runs a day: after two weeks every kind and tier had its turn."""
    watches, state, done = [explore(max_stops=1)], {}, set()
    for run in range(56):
        now = NOW + timedelta(hours=6 * run)
        inp = plan(watches, state=state)
        inp.now = now
        for task in [t for t in due_tasks(inp) if t.source == "ryanair"][:60]:
            state[task.key] = {"last_ok_at": now, "fails": 0, "last_count": 5}
            done.add((task.kind, task.tier))
    assert {("ryanair_day", 1), ("ryanair_day", 2), ("ryanair_day", 3), ("ryanair_returns", 3), ("ryanair_hub", 1), ("ryanair_hub", 2)} <= done
    near = [t for t in build_tasks(plan(watches)) if t.kind == "ryanair_day" and t.tier == 1]
    oldest = min(state[t.key]["last_ok_at"] for t in near)
    assert NOW + timedelta(hours=6 * 55) - oldest < timedelta(days=3)  # the next 60 days never go stale


def test_empty_far_dates_are_asked_less_often_but_near_ones_are_not():
    def due(key: str, hours: float, count: int) -> bool:
        st = {key: {"last_ok_at": NOW - timedelta(hours=hours), "fails": 0, "last_count": count}}
        return key in {t.key for t in due_tasks(plan([tunisia()], state=st))}

    assert due("google:BSL-NBE:day:w9", 80, 3) and not due("google:BSL-NBE:day:w9", 80, 0) and due("google:BSL-NBE:day:w9", 150, 0)
    assert due("google:BSL-NBE:day:w0", 5, 0)


def test_failing_tasks_sink_behind_untried_ones():
    st = {"google:BSL-NBE:day:w0": {"last_ok_at": None, "fails": 3, "last_count": 0}}
    keys = [t.key for t in due_tasks(plan([tunisia()], state=st)) if t.kind == "google_calendar"]
    assert keys.index("google:NBE-BSL:day:w0") < keys.index("google:BSL-NBE:day:w0")


def test_tunisia_candidates_come_before_explore():
    keys = [t.key for t in due_tasks(plan([tunisia(), explore()])) if t.kind == "google_calendar"]
    assert keys.index("google:FKB-TUN:day:w0") < keys.index("google:BSL-LIS:from18:w0")
