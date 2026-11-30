# CLAUDE.md — flight-tracker

Private flight price tracker for Ala (Tunisia mode + Explore mode).

- **Read `PLAN.md` first.** It holds the goals, the fixed decisions (§2), the roadmap (§8), the open questions (§9) and the stop-and-ask rules (§10).
- Work one roadmap phase at a time. Start with Phase 0 (probes in GitHub Actions) before building anything else.
- Stack: Python 3.12 fetcher (`fetcher/`) on GitHub Actions hourly (public repo) + Docker worker · Postgres (Neon) · Next.js + Tailwind on Vercel Hobby (`web/`) · Telegram alerts.
- Core design: store one-way legs, compute round trips / open-jaw / weekend patterns from them.
- Talk to Ala in English. Give complete files, not partial edits. Prefer plain commands over scripts.
