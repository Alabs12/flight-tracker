from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from conftest import NOW, ORIGIN_TIMES
from helpers import explore, tunisia, world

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
    assert {t.source for t in build_tasks(plan([tunisia(), explore()], config=AppConfig(disabled_sources=["google"])))} == {
        "kiwi",
        "volotea",
        "ryanair",
        "wizz",
    }


def test_no_active_watch_means_no_work():
    assert build_tasks(plan([])) == []


def test_config_ignores_bad_rows_and_merges_dicts():
    cfg = AppConfig.from_rows({"hubs": ["STN"], "tier1_days": "nonsense", "unknown": 1, "max_requests": {"wizz": 5}})
    assert cfg.hubs == ["STN"] and cfg.tier1_days == 60 and cfg.max_requests == {**AppConfig().max_requests, "wizz": 5}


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


# --- Kiwi, Tunisair, Volotea -------------------------------------------------------------------------


def test_kiwi_tunisia_asks_everything_at_once_and_comes_first():
    tasks = [t for t in due_tasks(plan([tunisia(), explore()])) if t.source == "kiwi"]
    assert tasks[0].kind == "kiwi_tunisia" and tasks[0].args["date_from"] == TODAY
    mine = [t for t in tasks if t.kind == "kiwi_tunisia"]
    assert next(t.args for t in mine if t.key == "kiwi:tunisia:out:w0")["origins"] == ["BSL", "FKB", "STR", "SXB"]
    for label in ("out", "back"):
        windows = sorted((t.args["date_from"], t.args["date_to"]) for t in mine if f":{label}:" in t.key)
        assert windows[0][0] == TODAY and windows[-1][1] == TODAY + timedelta(days=400)
        assert all(b[0] == a[1] + timedelta(days=1) for a, b in pairwise(windows))
        assert all((b - a).days <= 14 for a, b in windows)
    assert max(i for i, t in enumerate(tasks) if t.kind == "kiwi_tunisia") < min(i for i, t in enumerate(tasks) if t.kind != "kiwi_tunisia")


def test_kiwi_explore_days_thresholds_and_horizon():
    tasks = [t for t in build_tasks(plan([explore(max_stops=1)])) if t.kind == "kiwi_out"]
    assert {t.args["day"].isoweekday() for t in tasks} == {4, 5} and {t.args["origin"] for t in tasks} == {"BSL", "SXB", "FKB"}
    assert {t.args["max_stops"] for t in tasks} == {CFG.kiwi_max_stops} and all(t.args["dests"] is None for t in tasks)
    assert max(t.args["day"] for t in tasks) <= TODAY + timedelta(days=CFG.kiwi_horizon_days)
    fkb = next(t for t in tasks if t.args["origin"] == "FKB" and t.args["day"] == date(2026, 12, 4))
    assert fkb.args["dep_from"].isoformat() == "18:15:00" and fkb.interval_h == CFG.tier1_hours * CFG.kiwi_slowdown
    assert {t.args["max_stops"] for t in build_tasks(plan([explore()])) if t.kind == "kiwi_out"} == {0}


def test_kiwi_return_searches_use_known_affordable_destinations():
    cheap = {("BSL", "BCN"): Decimal(30), ("BSL", "KEF"): Decimal(300), ("SXB", "TLS"): Decimal(25)}
    stops = {("BSL", "TNG"): Decimal(80)}
    tasks = [t for t in build_tasks(plan([explore(max_stops=1)], cheapest=cheap, connecting=stops)) if t.kind == "kiwi_back"]
    assert {t.args["day"].isoweekday() for t in tasks} == {7, 1}
    assert {(t.args["home"], tuple(t.args["sources"]), t.args["max_stops"]) for t in tasks} == {
        ("BSL", ("BCN",), 0), ("SXB", ("TLS",), 0), ("BSL", ("TNG",), CFG.kiwi_max_stops),
    }  # fmt: skip
    assert not [t for t in build_tasks(plan([explore()])) if t.kind == "kiwi_back"]


def test_kiwi_volume_stays_polite():
    """Requests per day if everything were always on time (docs/CONFIG.md)."""
    cheap = {(o, f"X{i:02d}"): Decimal(30) for o in ("BSL", "SXB", "FKB") for i in range(40)}
    tasks = [t for t in build_tasks(plan([tunisia(), explore(max_stops=1)], cheapest=cheap, connecting=cheap)) if t.source == "kiwi"]
    assert sum(24 / t.interval_h for t in tasks) < 600
    everything = build_tasks(plan([tunisia(), explore(max_stops=1), world()], cheapest=cheap, connecting=cheap, world_dests=DESTS))
    daily = sum(24 / t.interval_h for t in everything if t.source == "kiwi") + 24 * CFG.world_details_per_run
    assert daily < CFG.max_requests["kiwi"] * 24  # the cap leaves room for all of it


def test_tunisair_candidates_are_probed_slowly_then_followed():
    route = lambda status: [Route(origin="SXB", dest="TUN", source="tunisair", scope="tunisia", status=status)]  # noqa: E731
    inp = plan([tunisia()])
    inp.routes = route("candidate")
    slow = [t for t in build_tasks(inp) if t.source == "tunisair"]
    assert len(slow) == 4 and {t.interval_h for t in slow} == {24 * 7}
    inp.routes = route("active")
    full = [t for t in build_tasks(inp) if t.source == "tunisair"]
    assert len(full) >= 13 and full[0].interval_h == CFG.tier1_hours * 2


def test_volotea_one_request_per_route():
    inp = plan([explore()])
    inp.routes = both("SXB", "TLS", "volotea", carrier="V7")
    (task,) = [t for t in build_tasks(inp) if t.kind == "volotea_pair"]
    assert task.args["origin"] == "SXB" and task.args["out_dows"] == [4, 5] and task.args["ret_dows"] == [1, 7]


def test_fewer_sources_share_the_whole_time():
    from flight_tracker.sources import FETCH_ORDER

    assert set(CFG.source_shares) == set(CFG.max_requests) == set(CFG.pacing_seconds) == set(FETCH_ORDER)
    assert abs(sum(CFG.source_shares.values()) - 1) < 1e-9


# --- World -------------------------------------------------------------------------------------------

DESTS = {"mid": [f"M{i:02d}" for i in range(50)], "far": [f"F{i:02d}" for i in range(75)]}


def world_tasks(bridges: bool = False, **kw):
    tasks = [t for t in build_tasks(plan([world(**kw.pop("watch", {}))], world_dests=DESTS, **kw)) if t.kind == "kiwi_sweep"]
    return [t for t in tasks if (":bridge:" in t.key) == bridges]


def test_every_band_is_swept_for_every_week_of_the_next_twelve_months():
    tasks = world_tasks()
    for band, nights, stops in (("near", (2, 4), 1), ("mid", (4, 9), 1), ("far", (7, 9), 2)):
        mine = sorted((t for t in tasks if f":{band}:" in t.key), key=lambda t: t.args["date_from"])
        assert 52 <= len(mine) <= 53
        assert {(t.args["nights"], t.args["max_stops"], tuple(t.args["origins"])) for t in mine} == {(nights, stops, ("BSL", "FKB", "SXB"))}
        assert mine[0].args["date_from"] <= TODAY + timedelta(days=7) and mine[-1].args["date_to"] >= TODAY + timedelta(days=358)
        assert all(t.interval_h <= 24 for t in mine)
    assert len({t.key for t in tasks}) == len(tasks)


def test_near_asks_for_anywhere_the_others_by_name():
    tasks = world_tasks()
    assert all(t.args["dests"] is None for t in tasks if ":near:" in t.key)
    assert all(t.args["dests"] == DESTS["far"] for t in tasks if ":far:" in t.key)
    weekend = next(t for t in tasks if ":near:" in t.key and t.args["date_from"] > TODAY + timedelta(days=10)).args
    assert (weekend["date_from"].isoweekday(), weekend["date_to"].isoweekday()) == (4, 6)
    assert {d for t in world_tasks(watch={"dests": ["BKK"]}) for d in t.args["dests"]} == {"BKK"}


def test_sweeps_are_rationed_per_run_and_come_after_tunisia():
    due = due_tasks(plan([tunisia(), world()], world_dests=DESTS))
    sweeps = [i for i, t in enumerate(due) if t.kind == "kiwi_sweep"]
    assert len(sweeps) == CFG.world_sweeps_per_run
    assert CFG.world_sweeps_per_run * 24 >= len(world_tasks())  # enough for a daily refresh
    core = [i for i, t in enumerate(due) if t.kind in ("kiwi_tunisia",)]
    assert max(core) < min(sweeps)


def test_leads_become_detail_searches():
    lead = {
        "watch_id": 3,
        "band": "far",
        "dest": "BKK",
        "out_date": TODAY + timedelta(days=60),
        "ret_date": TODAY + timedelta(days=68),
        "total_eur": Decimal("612.40"),
    }
    inp = plan([world(far_origins=["ZRH"])], leads=[lead, {**lead, "dest": "JFK"}, {**lead, "watch_id": 99}], world_dests=DESTS)
    tasks = [t for t in build_tasks(inp) if t.kind == "kiwi_detail"]
    assert [t.args["dest"] for t in tasks] == ["BKK", "JFK"]
    a = tasks[0].args
    assert a["nights"] == (6, 8) and a["max_stops"] == 2 and "ZRH" in a["origins"] and tasks[0].key.endswith(":8:612")
    cheaper = build_tasks(plan([world()], leads=[{**lead, "total_eur": Decimal(590)}], world_dests=DESTS))
    assert next(t for t in cheaper if t.kind == "kiwi_detail").key != tasks[0].key  # a new price is looked up at once


def test_world_watches_do_not_change_the_other_plans():
    key = lambda ws: {t.key for t in build_tasks(plan(ws)) if t.kind not in ("kiwi_sweep", "kiwi_detail")}  # noqa: E731
    assert key([tunisia(), explore(), world()]) == key([tunisia(), explore()])
