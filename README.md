# Flight tracker

Private price tracker for Ala: cheap **direct** flights to Tunisia, and cheap weekends **anywhere** from Basel,
Strasbourg and Karlsruhe. `PLAN.md` has the goals and fixed decisions.

```
GitHub Actions (4x a day)                     Neon Postgres                Vercel
  fetcher/  ── one-way fares ───────────────▶   fares + history   ◀──────  web/ (Next.js)
            ── trips, alerts ── Telegram        trip_cache, watches        "Refresh now" ─▶ workflow_dispatch
```

**Core idea:** only one-way legs are stored. Round trips, open-jaw and weekend patterns are computed from them.

| Folder | What |
|---|---|
| `db/migrations`, `db/seed` | Plain SQL. Airports, route candidates, default watches |
| `fetcher/` | Python 3.12: source adapters, planner (freshness tiers), trip engine, alerts |
| `web/` | Next.js app: results, watches, settings, health. Vercel root directory |
| `.github/workflows/` | `fetch` (cron), `probe`, `migrate`, `cleanup` (manual or monthly), `ci` |
| `docs/` | `DEPLOY.md` setup · `CONFIG.md` every setting · `sources.md` what works live · `DECISIONS.md` choices made |

How one run works (`fetcher/src/flight_tracker/runner.py`):

1. `planner.py` lists what the active watches need and what is due (60 days: every run, 180 days: daily, rest: every 3 days).
2. Sources run one after the other (Google, Ryanair, Wizz), each with a time share, a request cap and a circuit breaker.
3. Prices are stored; `fare_history` gets a row only when a price changes. Fares that a new answer contradicts are retired.
4. Google result pages add flight times for the cheapest trips, and stand in for Tunisia routes whose calendar failed.
5. `trips.py` builds the trips of every watch, `alerts.py` decides and dedupes, `telegram.py` sends.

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
| `run` | Full run. `--budget`, `--now`, `--record DIR`, `--fixtures DIR` |
| `recompute` | Trips and alerts from stored fares, no requests |
| `probe` | Live check of every source (`python probe.py` is the same) |
| `cleanup` | Size report; deletes only with `--confirm` |
| `telegram-chat-id`, `telegram-test` | Find your chat id, send a test message |
