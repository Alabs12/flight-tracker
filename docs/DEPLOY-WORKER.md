# Laptop worker (Linux Mint)

For your **private** laptop on your home network, not for the work laptop. The container starts with Docker and works while
the laptop is on; between runs it holds no database connection. It shares the queue with GitHub, so nothing is fetched twice.

## 1. Install Docker

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 docker-buildx git
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Log out and in again (or restart), then check:

```bash
docker compose version
docker run --rm hello-world
```

If `docker-compose-v2` is not found (older Mint): `sudo apt install -y docker-compose-plugin` after adding Docker's own
repository (https://docs.docker.com/engine/install/ubuntu/; on Mint use `$UBUNTU_CODENAME` instead of `$VERSION_CODENAME`).

## 2. Clone the repo

(After the repo is public, otherwise git asks for a login.)

```bash
cd ~
git clone https://github.com/Alabs12/flight-tracker.git
cd flight-tracker
```

## 3. Settings

```bash
cp .env.worker.example .env.worker
chmod 600 .env.worker
nano .env.worker
```

Fill in `DATABASE_URL` (the Neon string, same as the GitHub secret) and, if alerts should come right after a worker run, the two
Telegram values. Everything else can stay. No quotes around values.

## 4. Start

```bash
docker compose -f docker-compose.worker.yml up -d --build
docker compose -f docker-compose.worker.yml logs -f
```

Expected: `worker laptop: google, kiwi every 90 min`, then one line per source. Leave the log with Ctrl+C. In the app, **Health →
Workers** shows `laptop`. After every boot the container starts by itself; after standby it catches up within half a minute.

## Update

```bash
cd ~/flight-tracker
git pull && docker compose -f docker-compose.worker.yml up -d --build
docker image prune -f
```

## Stop

```bash
cd ~/flight-tracker
docker compose -f docker-compose.worker.yml stop      # until you start it again
docker compose -f docker-compose.worker.yml start
docker compose -f docker-compose.worker.yml down      # remove the container
```

Stopping in the middle of a run is fine: it ends after the current request, and open tasks are free again.

## Changes and trouble

| What | How |
|---|---|
| Other sources or interval | Edit `.env.worker`, then `docker compose -f docker-compose.worker.yml up -d` |
| `no database connection` | Network or `DATABASE_URL`. It tries again after 10 minutes |
| `kiwi is busy in another run` | GitHub is using that source right now. Normal: it looks again every 5 minutes for 30 minutes (`retry kiwi: ...`) and runs the source once it is free |
| `skipped: Neon estimate ...` | The Neon guard, see Health and Settings |
| Google error [13] | Rate limit at your address. It tries once more after 20 minutes. If it keeps failing, take `google` out of `WORKER_SOURCES` for a day |
