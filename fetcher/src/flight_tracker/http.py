"""Polite HTTP: jittered pacing, retries with exponential backoff, circuit breaker."""

from __future__ import annotations

import logging
import random
import time as time_module
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "flight-tracker/1.0 (personal use)"
# Only Wizz and Google: they answered nothing usable to the honest name on 2026-11-30 (docs/DECISIONS.md 31).
# One fixed value, never rotated. New sources must work with USER_AGENT or are not used.
BROWSER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"


class SourceError(Exception):
    """A request failed for good (after retries)."""


class NotFound(SourceError):
    """HTTP 404."""


class NotServed(Exception):
    """The source answered: it does not fly this route (any more). Not an error, nothing for the breaker."""


class Throttled(SourceError):
    """The source asks us to slow down. Never retried quickly; counts double for the breaker."""


class SourceBlocked(SourceError):
    """Bot protection refused us. We do not try to get around it: the breaker opens at once."""


class BudgetExceeded(SourceError):
    """The per-run request cap of this source is used up."""


class CircuitBreaker:
    """Stops a source for the rest of the run after `threshold` consecutive errors."""

    def __init__(self, threshold: int = 4) -> None:
        self.threshold = threshold
        self.consecutive = 0
        self.reason = ""
        self._last: Exception | None = None

    @property
    def throttled(self) -> bool:
        """Open, and the error that opened it was a request to slow down."""
        return self.open and isinstance(self._last, Throttled)

    @property
    def open(self) -> bool:
        return self.consecutive >= self.threshold

    def ok(self) -> None:
        self.consecutive = 0

    def error(self, exc: Exception) -> None:
        self.reason = f"{type(exc).__name__}: {exc}"
        self._last = exc
        if isinstance(exc, SourceBlocked):
            self.consecutive = self.threshold
        else:
            self.consecutive += 2 if isinstance(exc, Throttled) else 1


class PoliteClient:
    """httpx client that waits a random delay before every request and counts them.

    Pacing lives in an httpx event hook so that libraries which take an injected
    `httpx.Client` (Flywizz) are paced and counted too.
    """

    def __init__(
        self,
        *,
        pacing: tuple[float, float] = (1.0, 3.0),
        max_requests: int = 10_000,
        retries: int = 2,
        headers: dict[str, str] | None = None,
        user_agent: str = USER_AGENT,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time_module.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.pacing = pacing
        self.max_requests = max_requests
        self.retries = retries
        self.requests = 0
        self._sleep = sleep
        self._rng = rng or random.Random()
        self.client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Language": "en", **(headers or {})},
            timeout=30,
            follow_redirects=True,
            transport=transport,
            event_hooks={"request": [self._before_request]},
        )

    def _before_request(self, _request: httpx.Request) -> None:
        if self.requests >= self.max_requests:
            raise BudgetExceeded(f"request cap of {self.max_requests} reached")
        if self.requests:
            self._sleep(self._rng.uniform(*self.pacing))
        self.requests += 1

    def backoff(self, attempt: int) -> None:
        self._sleep(2 ** (attempt + 1) + self._rng.random())

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Retries network errors and 5xx. 429 -> Throttled, 401/403 -> SourceBlocked."""
        for attempt in range(self.retries + 1):
            try:
                response = self.client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                if attempt == self.retries:
                    raise SourceError(f"{type(exc).__name__} for {url}: {exc}") from exc
                self.backoff(attempt)
                continue
            if response.status_code >= 500 and attempt < self.retries:
                self.backoff(attempt)
                continue
            if response.status_code == 429:
                raise Throttled(f"HTTP 429 for {url}")
            if response.status_code in (401, 403):
                raise SourceBlocked(f"HTTP {response.status_code} for {url}")
            return response
        raise AssertionError("unreachable")

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        response = self.request("GET", url, params=params)
        if response.status_code == 404:
            raise NotFound(f"HTTP 404 for {response.url}")
        if response.status_code != 200:
            raise SourceError(f"HTTP {response.status_code} for {response.url}")
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError(f"non-JSON answer from {response.url}") from exc

    def close(self) -> None:
        self.client.close()
