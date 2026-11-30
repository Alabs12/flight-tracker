# Deployment

About 45 minutes, all on free plans. Do the steps in this order. Replace everything in `<angle brackets>`.

You collect these values on the way (keep them in your password manager, never in the repo):

| Value | From step | Goes to |
|---|---|---|
| `DATABASE_URL` | 2 | GitHub secret, Vercel |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | 4 | GitHub secret |
| `APP_PASSWORD`, `AUTH_SECRET` | 6 | Vercel |
| `GITHUB_TOKEN` (fine-grained) | 5 | Vercel |
| Web address | 6 | GitHub variable `WEB_URL` |

## 1. Push the code to GitHub

Create an empty repo named `flight-tracker` on https://github.com/new (no README, no .gitignore), then:

```bash
cd ~/Schreibtisch/flight-tracker
git remote add origin git@github.com:<your-github-name>/flight-tracker.git
git push -u origin main
```

The push starts the `ci` workflow. The `fetch` schedule is also live from now on and will fail until step 3 is
done; that is harmless. To avoid it: repo → Actions → fetch → "..." → Disable workflow, and enable it in step 8.

## 2. Neon database

1. https://console.neon.tech → **New project**. Name `flight-tracker`, region **AWS Frankfurt (eu-central-1)**.
   (Or Vercel → Storage → Neon; the result is the same.)
2. Click **Connect**, keep **Connection pooling ON**, copy the connection string. It looks like
   `postgresql://<user>:<password>@ep-...-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`
   (The fetcher drops `-pooler` by itself, because its locks need a direct connection.)
3. **Fix the compute at 0.25 CU**, see step 10.
4. Check the storage limit of the free plan on Neon's pricing page. If it is not 512 MB, change "Database limit" later
   in the app under Settings.

Create the tables and default data from your laptop:

```bash
cd ~/Schreibtisch/flight-tracker/fetcher
python3.12 -m venv .venv
.venv/bin/pip install -e .
DATABASE_URL='<your Neon connection string>' .venv/bin/python -m flight_tracker migrate
```

Expected output: `applied 001_init.sql`, `applied 002_...` and three `applied seed/...` lines. Running it again is safe.
(Alternative without Python: do step 3, then run the `migrate` workflow on GitHub.)

## 3. GitHub secrets

Repo → **Settings → Secrets and variables → Actions**.

Tab **Secrets** → New repository secret:

| Name | Value |
|---|---|
| `DATABASE_URL` | the Neon connection string |
| `TELEGRAM_BOT_TOKEN` | from step 4 |
| `TELEGRAM_CHAT_ID` | from step 4 |

Tab **Variables** → New repository variable (after step 6): `WEB_URL` = `https://<your-app>.vercel.app`

With the GitHub CLI instead (each secret command asks for the value, so nothing lands in your shell history):

```bash
gh secret set DATABASE_URL
gh secret set TELEGRAM_BOT_TOKEN
gh secret set TELEGRAM_CHAT_ID
gh variable set WEB_URL --body "https://<your-app>.vercel.app"
```

## 4. Telegram bot

1. In Telegram open **@BotFather**, send `/newbot`, choose a name and a username ending in `bot`.
   BotFather answers with the **token** (`123456789:AA...`).
2. Open your new bot (link in BotFather's answer) and press **Start**. Without this it may not write to you.
3. Get your chat id:

```bash
cd ~/Schreibtisch/flight-tracker/fetcher
TELEGRAM_BOT_TOKEN='<token>' .venv/bin/python -m flight_tracker telegram-chat-id
```

It prints something like `987654321 Ala`. The number is your `TELEGRAM_CHAT_ID`. Test it:

```bash
TELEGRAM_BOT_TOKEN='<token>' TELEGRAM_CHAT_ID='<number>' .venv/bin/python -m flight_tracker telegram-test
```

You should get "Flight tracker can reach you". Now store both values as GitHub secrets (step 3).

## 5. GitHub token for "Refresh now"

1. https://github.com/settings/personal-access-tokens/new (**fine-grained**).
2. Name `flight-tracker refresh`, expiration up to 1 year (put the date in your calendar).
3. Repository access: **Only select repositories** → `flight-tracker`.
4. Permissions → Repository permissions → **Actions: Read and write**. Nothing else.
5. Generate and copy the token (`github_pat_...`).

## 6. Vercel

1. https://vercel.com/new → import `flight-tracker`.
2. **Root Directory: `web`** (important). Framework: Next.js. Leave the build settings alone.
3. Environment variables (Production; add Preview only if you use previews):

| Name | Value |
|---|---|
| `DATABASE_URL` | the Neon connection string (pooled) |
| `APP_PASSWORD` | your login password, long and unique |
| `AUTH_SECRET` | output of `openssl rand -base64 32` |
| `GITHUB_TOKEN` | token from step 5 |
| `GITHUB_REPO` | `<your-github-name>/flight-tracker` |
| `GITHUB_BRANCH` | `main` |

4. Deploy, open the address and log in. The pages are still empty. Put the address into the GitHub variable `WEB_URL`.

Changing `AUTH_SECRET` later logs everybody out. Environment changes need a redeploy.

## 7. First run of `probe` (the Phase 0 gate)

Repo → Actions → **probe** → Run workflow. After about 2 minutes open the run; the summary shows a table.

| Source | Expected |
|---|---|
| kiwi | 2x OK (not yet known from GitHub's addresses) |
| volotea, tunisair | 1x OK each |
| ryanair | 5x OK |
| wizz | 2x OK |
| google | **pages** OK. Calendar OK, or error [13] (see below) |
| easyjet | FAIL with 403: expected, easyJet comes through Google |

- Calendar `[13]` but pages OK: fine. Tunisia prices come from pages, more slowly; Explore gets few Google prices.
- **Google pages fail too** (consent page, 429, ds:1 missing): PLAN §8 says stop here and decide; the alternatives cost
  money. Ryanair and Wizz keep working. Write the result into `docs/sources.md`.

## 8. First run of `fetch`

Actions → **fetch** → (enable it if you disabled it) → Run workflow → mode `fetch`. It takes up to 10 minutes.

The first runs only cover part of the routes: never-fetched tasks are worked off by priority. Expect Tunisia and the next weekends
first, and a complete picture after 1 to 2 days of hourly runs.

## 9. Check that everything works

- [ ] The fetch run is green, and its log ends with `trips per watch: ...`.
- [ ] App → **Health**: newest run `ok` or `partial`, the sources with a recent success, worker `github` is on.
- [ ] App → **Explore** shows trips, cheapest first; booking links open the right flight.
- [ ] App → **Tunisia** shows the heatmap once the first BSL/SXB fares are stored.
- [ ] Telegram: up to 10 deals plus one summary after the first run. A second run does not repeat them.
- [ ] **Refresh now** answers "Started. New prices in about 10 minutes." and a run appears under Actions.
- [ ] Next morning: there are scheduled runs under Actions (`schedule` trigger). GitHub may start them late.
- [ ] Phone: open the app → Share or menu → **Add to Home Screen**.
- [ ] After a week: Health → Neon compute below 70%, and close to the number in the Neon console.

Set a GitHub **spending limit of €0** (Settings → Billing → Budgets) so that it can never cost money.

## 10. Neon: fixed 0.25 CU

Neon console → your project → **Branches** → `main`/`production` → **Computes** → Edit: choose **Fixed size** (or minimum and maximum)
**0.25 CU**, "suspend after inactivity" on (5 minutes is fixed on the free plan) → Save. Otherwise a busy moment scales up and the
100 CU-hours are gone sooner. The app's Settings must say the same size (default 0.25).

## 11. Make the repo public

Unlimited Actions minutes, and hourly runs start by themselves (a private repo only gets the 4 old runs a day).

1. Decide about the history first (secret scan in the session summary; the commits carry your e-mail address).
2. Repo → **Settings → General → Danger Zone → Change repository visibility → Public**.
3. Settings → **Actions → General** → "Approval for running fork pull request workflows": **Require approval for all external contributors**.
   "Workflow permissions": **Read repository contents** (the keepalive workflow asks for its own right).
4. Settings → **Advanced Security**: switch on **Secret scanning** and **Push protection**.
5. GitHub secrets stay secret: workflows from forks never get them. The Actions logs are public; the fetcher removes addresses and tokens.
6. Actions → **keepalive** → Run workflow once. It must list `fetch.yml: active`.

## 12. Laptop worker

See `DEPLOY-WORKER.md`.

## Updates and trouble

| Task | How |
|---|---|
| New code | `git push`. Vercel deploys by itself; the next fetch uses the new code |
| New file in `db/migrations` | The next `fetch` run applies it. At once: run the `migrate` workflow |
| Wrong or old results after editing a watch | Watch page → Recompute results |
| Google error [13] every run | Settings: lower `google` in "Request cap per run" to 10, raise the pause to `[6, 12]` |
| A source is down for days | Telegram tells you after 3 runs; the error is on Health. Disable it under Settings if needed |
| Database nearly full | Run the `cleanup` workflow with `confirm` = `DELETE` (removes departed flights with their history) |
| Neon estimate above 70% | Settings: lower "Fetch time per run"; `.env.worker`: raise `WORKER_INTERVAL_MIN` |
| Kiwi refused (403/429) | It pauses by itself. If it stays: Settings → Disabled sources `kiwi`, and no other address to get around it |
| No scheduled runs for days | Actions → fetch: enabled? Run `keepalive` by hand |
| "Refresh now" says the token was refused | Create a new token (step 5), update it in Vercel, redeploy |
