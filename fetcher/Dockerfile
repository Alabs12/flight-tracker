# Laptop worker (docs/DEPLOY-WORKER.md). Builds on amd64 and arm64: every dependency has wheels for both.
# Build context is the repo root.
FROM python:3.12-slim AS build
WORKDIR /build
COPY fetcher/pyproject.toml ./
# Only the dependencies: this layer is reused as long as pyproject.toml does not change.
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > requirements.txt \
 && python -m venv /venv \
 && /venv/bin/pip install --no-cache-dir --only-binary=:all: -q -r requirements.txt \
 && /venv/bin/pip uninstall -y -q pip \
 && find /venv -name __pycache__ -type d -prune -exec rm -rf {} +

FROM python:3.12-slim
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin worker
ENV PATH=/venv/bin:$PATH PYTHONPATH=/app/fetcher/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /venv /venv
COPY fetcher/src /app/fetcher/src
WORKDIR /app/fetcher
USER worker
CMD ["python", "-m", "flight_tracker", "worker"]
