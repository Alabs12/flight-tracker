"""Command line: python -m flight_tracker <command>."""

from __future__ import annotations

import argparse
import logging
import os
import statistics
import sys
import time
from collections.abc import Callable
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

from . import cleanup, db
from .config import AppConfig, Env
from .deals import fit_prior
from .fx import Fx
from .redact import RedactingFormatter, redact
from .replay import RecordingTransport, ReplayTransport
from .runner import Runner
from .sources import FETCH_ORDER, build_sources
from .telegram import Telegram, TelegramError
from .worker import Worker, WorkerConfig

log = logging.getLogger("flight_tracker")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flight-tracker")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("migrate", help="apply db/migrations and seeds")
    p.add_argument("--no-seed", action="store_true")

    p = sub.add_parser("run", help="one fetch run (fetch, trips, alerts)")
    p.add_argument("--budget", type=int, help="seconds for fetching (default: app setting)")
    p.add_argument("--sources", help="comma-separated, default: all")
    p.add_argument("--now", help="pretend it is this moment, e.g. 2026-11-30T10:00 (UTC)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--record", type=Path, help="save real responses as fixtures")
    mode.add_argument("--fixtures", type=Path, help="no network: answer from saved fixtures")

    p = sub.add_parser("worker", help="long-running loop, see docs/DEPLOY-WORKER.md (WORKER_* variables)")
    p.add_argument("--once", action="store_true", help="one run, then exit")
    p.add_argument("--fixtures", type=Path, help="no network: answer from saved fixtures")
    p.add_argument("--now")

    p = sub.add_parser("recompute", help="rebuild trips and send alerts without fetching")
    p.add_argument("--now")

    p = sub.add_parser("probe", help="test every source live and print a table")
    p.add_argument("--only", choices=[*FETCH_ORDER, "easyjet"], action="append")
    p.add_argument("--record", type=Path)

    p = sub.add_parser("cleanup", help="database size report; deletes old departures only with --confirm")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--keep-days", type=int, default=90)

    sub.add_parser("calibrate", help="fit the distance prior of the deal score to the stored fares and print it")
    sub.add_parser("telegram-test", help="send a test message to TELEGRAM_CHAT_ID")
    sub.add_parser("telegram-chat-id", help="list chat ids that wrote to the bot")

    args = parser.parse_args(argv)
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for noisy in ("httpx", "httpcore", "Flywizz"):  # httpx logs full URLs, including the bot token
        logging.getLogger(noisy).setLevel(logging.WARNING)
    env = Env.load()
    command = {
        "migrate": _migrate, "run": _run, "recompute": _run, "worker": _worker, "probe": _probe, "cleanup": _cleanup, "calibrate": _calibrate,
        "telegram-test": _telegram_test, "telegram-chat-id": _telegram_chat_id,
    }[args.command]  # fmt: skip
    try:
        return command(args, env)
    except db.DatabaseUnavailable as exc:
        log.error("%s", exc)
    except Exception:  # a plain traceback would bypass the redaction of public logs
        log.exception("%s failed", args.command)
    return 1


def _migrate(args: argparse.Namespace, env: Env) -> int:
    with db.connect(env.database_url) as conn:
        for name in db.migrate(conn, seed=not args.no_seed):
            print("applied", name)
    return 0


def _parse_now(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("UTC")) if text else None


def _no_sleep(_seconds: float) -> None:
    """Fixture mode needs no pacing."""


def _worker(args: argparse.Namespace, env: Env) -> int:
    options: dict = {"now": _parse_now(args.now)}
    if args.fixtures:
        options |= {"transport": ReplayTransport(args.fixtures), "sleep": _no_sleep}
    worker = Worker(WorkerConfig.load(), env, max_runs=1 if args.once else None, runner_options=options)
    worker.install_signals()
    worker.loop()
    return 0


def _run(args: argparse.Namespace, env: Env) -> int:
    transport: RecordingTransport | ReplayTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    if getattr(args, "record", None):
        transport = RecordingTransport(args.record)
    elif getattr(args, "fixtures", None):
        transport = ReplayTransport(args.fixtures)
        sleep = _no_sleep

    only = [s.strip() for s in (getattr(args, "sources", None) or "").split(",") if s.strip()] or None
    with db.connect(env.database_url) as conn:
        runner = Runner(
            conn, env, now=_parse_now(args.now), transport=transport, budget=getattr(args, "budget", None), sleep=sleep, only=only
        )  # fmt: skip
        result = runner.run("recompute" if args.command == "recompute" else "fetch")
    for name, s in result.stats.items():
        print(f"{name:8} {s.status:8} tasks {s.done}/{s.due}  failed {s.failed}  fares {s.seen} ({s.changed} changed)  {redact(s.last_error)}")
    print(f"trips per watch: {result.trips}  alerts: {result.alerts_new} new, {result.alerts_sent} messages sent")
    print(f"database egress: {result.egress.summary(10)}")
    for note in result.notes:
        print("note:", redact(note))
    if isinstance(transport, ReplayTransport):
        print(f"fixtures: {transport.hits} answered, {len(transport.misses)} without a fixture (empty answer)")
    return 0  # source failures are reported on the health page, they never fail the job


def _probe(args: argparse.Namespace, env: Env) -> int:
    config = AppConfig()
    config.pacing_seconds["google"] = (6.0, 9.0)
    transport = RecordingTransport(args.record) if args.record else None
    sources = build_sources(config, {}, Fx(), transport=transport)
    names = args.only or [*FETCH_ORDER, "easyjet"]
    results = [r for n in names for r in sources[n].probe(date.today())]
    print(f"\n{'source':8} {'result':6} {'check':36} detail")
    print("-" * 110)
    for r in results:
        print(f"{r.source:8} {'OK' if r.ok else 'FAIL':6} {r.check:36} {redact(r.detail)}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("| Source | Result | Check | Detail |\n|---|---|---|---|\n")
            fh.writelines(f"| {r.source} | {'✅' if r.ok else '❌'} | {r.check} | {redact(r.detail).replace('|', '/')} |\n" for r in results)
    # easyJet is expected to be blocked; the probe fails only if a source we rely on is fully down.
    down = [n for n in names if n != "easyjet" and not any(r.ok for r in results if r.source == n)]
    if down:
        print(f"\nNOT WORKING: {', '.join(down)} (see docs/sources.md)")
    return 1 if down else 0


def _calibrate(_args: argparse.Namespace, env: Env) -> int:
    """Prints the fit; nothing is changed. To use it: Settings, "Distance prior"."""
    with db.connect(env.database_url) as conn:
        homes = sorted({o for w in db.load_watches(conn) for o in (*w.origins, *w.far_origins)})
        points = db.calibration_points(conn, homes)
        current = db.load_config(conn).deal_prior
    if len(points) < 50:
        print(f"only {len(points)} data points, too few for a fit")
        return 1
    fitted = fit_prior(points, current)
    for name, prior in (("now", current), ("fit", fitted)):
        off = statistics.median(abs(p - prior.price(km)) / p for km, p in points)
        print(f"{name}: {prior.model_dump_json()}  median error {100 * off:.0f} %")
    print(f"{len(points)} data points")
    for a, b in pairwise((0, 600, 1000, 1500, 2500, 3500, 4500, 6000, 7500, 9000, 10500, 13000, 20000)):
        inside = [p for km, p in points if a <= km < b]
        if inside:
            print(f"{a:>6}-{b:<6} km  n={len(inside):<5} median {statistics.median(inside):6.0f}  prior {fitted.price((a + b) / 2):6.0f}")
    return 0


def _cleanup(args: argparse.Namespace, env: Env) -> int:
    with db.connect(env.database_url) as conn:
        config = db.load_config(conn)
        info = cleanup.report(conn, config)
        print(info)
        if args.confirm:
            print(f"deleted {cleanup.purge(conn, datetime.now(ZoneInfo('UTC')), args.keep_days)} departed fares with their history")
        elif info["pct"] >= config.db_warn_pct:
            print(f"Above {config.db_warn_pct}%: nothing deleted. Run the cleanup workflow with confirm=DELETE to remove departed fares.")
            if env.telegram_bot_token and env.telegram_chat_id:
                Telegram(env.telegram_bot_token).send(
                    env.telegram_chat_id,
                    f"🗄 Database at {info['pct']}% ({info['size_mb']} MB). Run the <b>cleanup</b> workflow with confirm=DELETE to remove "
                    f"{info['departed_fares']} departed fares and their history. Nothing was deleted.",
                )
    return 0


def _telegram_test(_args: argparse.Namespace, env: Env) -> int:
    if not env.telegram_bot_token or not env.telegram_chat_id:
        print("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID first.", file=sys.stderr)
        return 1
    try:
        Telegram(env.telegram_bot_token).send(env.telegram_chat_id, "✅ Flight tracker can reach you.")
    except TelegramError as exc:
        print(f"Telegram refused: {exc}", file=sys.stderr)
        return 1
    print("sent")
    return 0


def _telegram_chat_id(_args: argparse.Namespace, env: Env) -> int:
    if not env.telegram_bot_token:
        print("Set TELEGRAM_BOT_TOKEN first.", file=sys.stderr)
        return 1
    chats = {}
    for update in Telegram(env.telegram_bot_token).updates():
        chat = (update.get("message") or update.get("my_chat_member") or {}).get("chat")
        if chat:
            chats[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
    for chat_id, name in chats.items():
        print(chat_id, name)
    if not chats:
        print("No messages yet: open your bot in Telegram, press Start, then run this again.")
    return 0
