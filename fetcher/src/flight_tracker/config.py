"""Settings: secrets come from the environment, everything else from `app_settings`
(editable in the web UI) with the defaults below. docs/CONFIG.md lists them all."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .deals import Penalties, Prior

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Env:
    database_url: str
    telegram_bot_token: str
    telegram_chat_id: str
    web_url: str
    trigger: str
    worker: str = "local"

    @classmethod
    def load(cls) -> Env:
        _load_dotenv(REPO_ROOT / "fetcher" / ".env")
        get = lambda k: (os.environ.get(k) or "").strip()  # noqa: E731
        return cls(
            database_url=get("DATABASE_URL"),
            telegram_bot_token=get("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=get("TELEGRAM_CHAT_ID"),
            web_url=get("WEB_URL").rstrip("/"),
            trigger=get("GITHUB_EVENT_NAME") or ("worker" if get("WORKER_NAME") else "local"),
            worker="github" if get("GITHUB_ACTIONS") else get("WORKER_NAME") or "local",
        )


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader; real environment variables always win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


class AppConfig(BaseModel):
    """Keys equal `app_settings.key`. Unknown keys are ignored, bad values fall back to the default."""

    model_config = ConfigDict(extra="ignore")

    # --- horizon and freshness tiers (PLAN §7) ---
    horizon_days: int = 400
    tier1_days: int = 60
    tier2_days: int = 180
    tier1_hours: float = 4.5  # minimum age before a near date is asked again; runs come hourly
    tier2_hours: float = 22
    tier3_hours: float = 70
    stale_days: tuple[int, int, int] = (3, 6, 14)  # per tier: older fares are not used for trips

    # --- budget and politeness ---
    run_budget_seconds: int = 480
    source_shares: dict[str, float] = {"kiwi": 0.45, "google": 0.15, "tunisair": 0.08, "volotea": 0.07, "ryanair": 0.15, "wizz": 0.10}
    min_source_seconds: int = Field(default=45, ge=0, le=90)  # guaranteed to every enabled source
    max_requests: dict[str, int] = {"kiwi": 40, "google": 20, "tunisair": 10, "volotea": 8, "ryanair": 45, "wizz": 35}
    google_window_days: int = Field(default=31, ge=7, le=61)  # calendar request size; longer ones failed more often (docs/sources.md)
    google_detail_pages: int = 10
    google_fallback_pages: int = 25  # result pages per run while the calendar is refused
    pacing_seconds: dict[str, tuple[float, float]] = {
        "kiwi": (3.0, 6.0),
        "tunisair": (2.0, 4.0),
        "volotea": (2.0, 4.0),
        "ryanair": (1.0, 3.0),
        "wizz": (1.0, 3.0),
        "google": (4.0, 8.0),
    }
    breaker_threshold: int = 4
    expensive_route_factor: float = 1.5  # routes whose best trip is above factor x max price ...
    expensive_route_slowdown: float = 3.0  # ... are refreshed this many times less often
    disabled_sources: list[str] = []
    lease_minutes: int = Field(default=15, ge=13, le=120)  # longer than a run may last, so only crashed runs lose tasks
    kiwi_horizon_days: int = 180  # Explore; Tunisia uses horizon_days
    kiwi_max_stops: int = Field(default=2, ge=0, le=3)
    kiwi_slowdown: float = 3.0  # Explore searches are refreshed this many times less often than the tier says
    kiwi_return_dests: int = 25  # airports per "back home" request

    # --- vacation rules ---
    half_day_return_arrival: time = time(10, 0)
    night_arrival_cutoff: time = time(3, 0)  # landing before this counts as the evening before

    # --- self-transfer ---
    hubs: list[str] = ["STN", "BGY", "BCN", "BUD", "PMI"]
    min_connection_minutes: int = 180
    min_dest_hours: int = 12
    hub_horizon_days: int = 120

    # --- alerts ---
    alert_redrop_eur: Decimal = Decimal("10")  # same or similar trip again only when this much cheaper
    alert_group_eur: Decimal = Decimal("10")  # same destination, overlapping dates, within this: one thing
    deal_pct: float = 40  # % below "usually": the deal label in the app (messages use the fixed limits below)
    mistake_pct: float = 60
    deal_prior: Prior = Prior()
    deal_penalties: Penalties = Penalties()
    deal_full_fares: int = 15  # stored fares of country + month that replace the prior
    deal_full_days: int = 7  # or days of history of the exact route
    # --- messages: one formula on real prices (DECISIONS 87) ---
    cheap_base_eur: float = 20  # a deal costs at most this ...
    cheap_eur_per_km: float = 0.03  # ... plus this per km from home (Jeddah 4,030 km: 141 €, Istanbul 1,820 km: 75 €)
    home_airport: str = "BSL"  # distances are measured from here, also for trips from Frankfurt
    tunisia_weight: float = 1.7  # Tunisia may cost this many times the line (Enfidha about 100 €)
    priority_dests: list[str] = ["JED", "MED"]  # places to go back to, visited or not ...
    priority_weight: float = 1.3  # ... at this many times the line (Jeddah about 180 €)
    tunisia_free_days: float = 3.5  # vacation days before the price must be lower
    priority_free_days: float = 7
    km_per_free_day: float = 1000  # elsewhere 1 free day per this many km, at least 1
    bridge_extra_days: float = 1  # a bridge over a Baden-Württemberg holiday: one free day more
    vacation_penalty_pct: float = 15  # each day beyond the free ones lowers the deal price by this
    unusual_regions: list[str] = ["asia", "africa", "latin_america", "middle_east"]  # come before Europe, as does ...
    unusual_min_km: float = 2500  # ... anything this far
    mistake_factor: float = Field(default=0.5, gt=0, le=1)  # at most this share of every other date's cheapest price ...
    mistake_min_dates: int = Field(default=8, ge=2)  # ... with that many other dates known: passes any price limit
    bridge_boost: float = 10  # a bridge over a holiday ranks as if this many % cheaper
    bridge_max_days: float = 2  # a bridge costs 0.5 to this many vacation days; Europe messages allow that many
    bridge_nights: tuple[int, int] = (2, 5)  # Explore's extra search around holidays
    bridge_search: bool = True  # Explore pattern and World sweeps around holidays

    # --- World ---
    world_sweeps_per_run: int = 8
    world_details_per_run: int = 6
    world_sweep_hours: float = 22
    # --- tips from deal sites (DECISIONS 86) ---
    tip_feeds: list[str] = ["travel-dealz", "fly4free"]  # empty: none read
    tip_hours: float = 3  # each feed at most this often
    tip_days: int = 14  # a tipped place is swept by name this long
    tip_max: int = 20  # at most this many tipped places at once
    source_fail_alert_runs: int = 3

    # --- misc ---
    pax: int = 1
    browse_factor: float = 1.5  # trips up to factor x max price are kept for browsing
    trips_per_out_date: int = 12
    max_cached_trips: int = 6000
    db_limit_mb: int = 512
    db_warn_pct: int = 70
    actions_minutes_limit: int = 0  # 0 = unlimited (public repo)
    actions_minutes_warn: int = 1600
    run_overhead_seconds: int = 75

    # --- Neon free plan ---
    neon_cu_hours: float = 100  # included per month; 0 = no limit, no guard
    neon_compute_cu: float = 0.25
    neon_idle_minutes: int = 5  # Neon suspends after this long without queries
    neon_other_hours_day: float = 1.0  # allowance for visits to the app
    neon_warn_pct: int = 70
    neon_skip_pct: int = 90
    neon_guard: bool = True  # skip runs above neon_skip_pct
    neon_transfer_gb: float = 5  # network transfer included per month (GB of 10^9 bytes); 0 = no limit, no guard
    egress_tunisia_pct: int = Field(default=80, ge=10, le=100)  # projected above this: only Tunisia is fetched, rebuilt and reported
    egress_skip_pct: int = Field(default=95, ge=10, le=100)  # ... above this: fetch runs are skipped
    egress_guard: bool = True

    @classmethod
    def from_rows(cls, rows: dict[str, Any]) -> AppConfig:
        good: dict[str, Any] = {}
        for key, value in rows.items():
            if key not in cls.model_fields:
                continue
            try:
                cls(**{key: value})
            except ValidationError:
                continue
            good[key] = value
        # Dict settings are merged, so overriding one source keeps the others.
        base = cls()
        for key in ("source_shares", "max_requests", "pacing_seconds"):
            if key in good:
                good[key] = {**getattr(base, key), **good[key]}
        return cls(**good)
