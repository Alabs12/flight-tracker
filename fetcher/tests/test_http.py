import random

import httpx
import pytest

from flight_tracker.http import BudgetExceeded, CircuitBreaker, PoliteClient, SourceBlocked, SourceError, Throttled


def client(answers, **kw):
    sleeps: list[float] = []
    it = iter(answers)

    def handler(_request):
        answer = next(it)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={"ok": True})

    c = PoliteClient(transport=httpx.MockTransport(handler), sleep=sleeps.append, rng=random.Random(1), **kw)
    return c, sleeps


def test_pacing_is_jittered_and_skips_the_first_request():
    c, sleeps = client([200, 200, 200], pacing=(1, 3))
    for _ in range(3):
        c.get_json("https://x.test/")
    assert len(sleeps) == 2 and all(1 <= s <= 3 for s in sleeps) and sleeps[0] != sleeps[1]
    assert c.requests == 3


def test_server_errors_are_retried_with_growing_backoff():
    c, sleeps = client([500, 502, 200], pacing=(0, 0))
    assert c.get_json("https://x.test/") == {"ok": True}
    backoffs = [s for s in sleeps if s]
    assert len(backoffs) == 2 and backoffs[1] > backoffs[0] >= 2


def test_network_errors_end_as_source_error():
    c, _ = client([httpx.ConnectError("down")] * 3, pacing=(0, 0))
    with pytest.raises(SourceError, match="ConnectError"):
        c.get_json("https://x.test/")


@pytest.mark.parametrize(("status", "error"), [(429, Throttled), (403, SourceBlocked), (401, SourceBlocked), (404, SourceError)])
def test_refusals_are_not_retried(status, error):
    c, _ = client([status], pacing=(0, 0))
    with pytest.raises(error):
        c.get_json("https://x.test/")
    assert c.requests == 1


def test_request_cap():
    c, _ = client([200, 200], max_requests=1)
    c.get_json("https://x.test/")
    with pytest.raises(BudgetExceeded):
        c.get_json("https://x.test/")


def test_breaker_opens_after_consecutive_errors_only():
    b = CircuitBreaker(3)
    b.error(SourceError("a"))
    b.error(SourceError("b"))
    b.ok()
    b.error(SourceError("c"))
    b.error(SourceError("d"))
    assert not b.open
    b.error(SourceError("e"))
    assert b.open and "e" in b.reason


def test_throttling_counts_double_and_a_block_opens_at_once():
    b = CircuitBreaker(4)
    b.error(Throttled("13"))
    assert not b.open
    b.error(Throttled("13"))
    assert b.open
    b = CircuitBreaker(4)
    b.error(SourceBlocked("403"))
    assert b.open


def test_breaker_knows_whether_throttling_opened_it():
    b = CircuitBreaker(4)
    b.error(Throttled("13"))
    assert not b.throttled  # not open yet
    b.error(Throttled("13"))
    assert b.throttled
    b = CircuitBreaker(4)
    for exc in (Throttled("13"), SourceError("a"), SourceError("b")):
        b.error(exc)
    assert b.open and not b.throttled  # something else is wrong
    b = CircuitBreaker(4)
    b.error(SourceBlocked("403"))
    assert b.open and not b.throttled
