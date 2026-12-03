# Flight tracker

> **Private tool, not affiliated with any airline or search site.** No support, no service: the code is public, the data is not.
> It reads public fare pages slowly and never works around bot protection.

Private price tracker: cheap **direct** flights to Tunisia, and cheap weekends **anywhere** from Basel,
Strasbourg and Karlsruhe. `PLAN.md` has the goals and fixed decisions.

```
GitHub Actions (hourly)                       Neon Postgres                Vercel
  fetcher/  ── one-way fares ───────────────▶   fares + history   ◀──────  web/ (Next.js)
            ── trips, alerts ── Telegram        trip_cache, watches        "Refresh now" ─▶ workflow_dispatch
Laptop worker (Docker, evenings)              task queue (leases)
  same fetcher/ ────────────────────────────▶   shared by both
```

**Core idea:** only one-way legs are stored. Round trips, open-jaw and weekend patterns are computed from them.

| Folder | What |
|---|---|
| `db/migrations`, `db/seed` | Plain SQL. Airports, route candidates, default watches |
| `fetcher/` | Python 3.12: source adapters, planner (freshness tiers), trip engine, alerts |
| `web/` | Next.js app: flight search, map (MapLibre + OpenFreeMap), watches, settings, health. Vercel root directory |
| `.github/workflows/` | `fetch` (hourly), `keepalive`, `probe`, `migrate`, `cleanup` (manual or monthly), `ci` |
| `docker-compose.worker.yml` | The laptop worker, see `docs/DEPLOY-WORKER.md` |
| `docs/` | `DEPLOY.md` setup · `DEPLOY-WORKER.md` laptop worker · `CONFIG.md` every setting · `sources.md` what works live · `DECISIONS.md` choices made |

How one run works (`fetcher/src/flight_tracker/runner.py`):

1. `planner.py` lists what the active watches need and what is due (60 days: every 4.5 h, 180 days: daily, rest: every 3 days).
2. Sources run one after the other (Kiwi, Google, Tunisair, Volotea, Ryanair, Wizz), each with a time share, a request cap and a
   circuit breaker. Tasks are leased in Postgres and a source is locked while a run uses it, so GitHub and the laptop never collide.
3. Prices are stored; `fare_history` gets a row only when a price changes. Fares that a new answer contradicts are retired.
4. Google result pages add flight times for the cheapest trips, and stand in for Tunisia routes whose calendar failed.
5. World: Kiwi sweeps (one price per city and week) and return tickets for the best finds.
6. The same flight from several sources becomes one fare at the cheapest price. `trips.py` builds the trips of every watch, `deals.py` rates them, `alerts.py` picks the one message of the run (Tunisia, then World, then short trips; never a visited place), `telegram.py` sends it.

## Local development

Needs Docker, Python 3.12 and Node 20.9 or newer (24 recommended).

```bash
docker compose up -d --wait

cd fetcher
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
.venv/bin/python -m flight_tracker migrate
```

Run the pipeline without network, from the recorded answers:

```bash
.venv/bin/python -m flight_tracker run --fixtures tests/fixtures/live --now 2026-11-30T09:40
WORKER_SOURCES=kiwi,tunisair,volotea .venv/bin/python -m flight_tracker worker --once --fixtures tests/fixtures/worker
```

Run it for real (4 to 10 minutes; Telegram stays silent without a token):

```bash
.venv/bin/python -m flight_tracker run --budget 200
```

Web app on http://localhost:3100 :

```bash
cd web
npm ci
cp .env.example .env.local      # set APP_PASSWORD and AUTH_SECRET
npm run dev
```

## Checks

```bash
cd fetcher && .venv/bin/ruff check . && .venv/bin/mypy && .venv/bin/pytest -q
cd web && npm run lint && npm run typecheck && npm test && npm run build
```

The database tests use their own database `flight_test`, which is wiped for every test.

## Commands

| Command (`python -m flight_tracker ...`) | Does |
|---|---|
| `migrate` | New migrations once, then the idempotent seeds |
| `run` | Full run. `--sources`, `--budget`, `--now`, `--record DIR`, `--fixtures DIR` |
| `worker` | Long-running loop (`WORKER_*` variables). `--once`, `--fixtures DIR` |
| `recompute` | Trips and alerts from stored fares, no requests |
| `probe` | Live check of every source (`python probe.py` is the same) |
| `cleanup` | Size report; deletes only with `--confirm` |
| `calibrate` | Fits the distance prior of the deal score to the stored fares, changes nothing |
| `telegram-chat-id`, `telegram-test` | Find your chat id, send a test message |
