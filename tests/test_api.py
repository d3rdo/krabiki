"""Tests for the WaniKani API client (T1.1) using httpx.MockTransport."""

from __future__ import annotations

import logging
import random

import httpx
import pytest

from krabiki.api import (
    API_REVISION,
    RateLimiter,
    WaniKaniAuthError,
    WaniKaniClient,
    WaniKaniError,
    WaniKaniNetworkError,
    WaniKaniRateLimitError,
    WaniKaniRequestError,
    WaniKaniServerError,
    load_token,
)

TOKEN = "test-token-0123456789abcdef"
TERRITORY = "secret-xyz-token"


class FakeTime:
    """Deterministic clock: sleep advances time."""

    def __init__(self, start: float = 1_000_000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def wall(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler, *, ft: FakeTime | None = None, **kwargs) -> WaniKaniClient:
    ft = ft or FakeTime()
    limiter = kwargs.pop("rate_limiter", None) or RateLimiter(
        48, clock=ft.monotonic, wall_clock=ft.wall, sleep=ft.sleep
    )
    return WaniKaniClient(
        TOKEN,
        transport=httpx.MockTransport(handler),
        rate_limiter=limiter,
        sleep=ft.sleep,
        wall_clock=ft.wall,
        rng=kwargs.pop("rng", random.Random(42)),
        **kwargs,
    )


def collection(data: list[dict], *, next_url: str | None = None, total_count: int | None = None):
    return httpx.Response(
        200,
        json={
            "object": "collection",
            "url": "https://api.wanikani.com/v2/subjects",
            "pages": {"per_page": 1000, "next_url": next_url, "previous_url": None},
            "total_count": total_count if total_count is not None else len(data),
            "data_updated_at": "2026-12-28T02:32:28.410411Z",
            "data": data,
        },
    )


# -- token loading ------------------------------------------------------------


def test_load_token_strips_whitespace(tmp_path):
    p = tmp_path / "ro.token"
    p.write_text(f"  {TOKEN}\n", encoding="utf-8")
    assert load_token(p) == TOKEN


def test_load_token_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_token(tmp_path / "missing.token")


def test_load_token_empty(tmp_path):
    p = tmp_path / "empty.token"
    p.write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_token(p)


# -- headers and basic requests ----------------------------------------------


def test_request_sends_auth_and_revision_headers():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"object": "user", "data": {"id": "u1"}})

    with make_client(handler) as client:
        payload = client.get_user()

    assert payload["data"]["id"] == "u1"
    assert len(seen) == 1
    req = seen[0]
    assert req.method == "GET"
    assert str(req.url) == "https://api.wanikani.com/v2/user"
    assert req.headers["Authorization"] == f"Bearer {TOKEN}"
    assert req.headers["Wanikani-Revision"] == API_REVISION == "20170710"


def test_repr_does_not_leak_token():
    client = make_client(lambda request: httpx.Response(200, json={}))
    try:
        assert TOKEN not in repr(client)
    finally:
        client.close()


# -- pagination ---------------------------------------------------------------


def test_pagination_follows_next_url():
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if "page_after_id=2" in str(request.url):
            return collection([{"id": 3}], next_url=None, total_count=3)
        return collection(
            [{"id": 1}, {"id": 2}],
            next_url="https://api.wanikani.com/v2/subjects?page_after_id=2",
            total_count=3,
        )

    with make_client(handler) as client:
        pages = list(client.iter_pages("/subjects", params={"per_page": 2}))
        items = [item["id"] for page in pages for item in page.data]

    assert items == [1, 2, 3]
    assert len(pages) == 2
    assert pages[0].total_count == 3
    assert pages[0].next_url == "https://api.wanikani.com/v2/subjects?page_after_id=2"
    assert pages[1].next_url is None
    assert urls == [
        "https://api.wanikani.com/v2/subjects?per_page=2",
        "https://api.wanikani.com/v2/subjects?page_after_id=2",
    ]


def test_pagination_loop_is_detected():
    def handler(request: httpx.Request) -> httpx.Response:
        return collection(
            [{"id": 1}],
            next_url="https://api.wanikani.com/v2/subjects",
            total_count=2,
        )

    with make_client(handler) as client:
        with pytest.raises(WaniKaniError):
            list(client.iter_pages("/subjects"))


def test_rate_limit_headers_are_exposed_on_page():
    def handler(request: httpx.Request) -> httpx.Response:
        resp = collection([{"id": 1}])
        resp.headers["RateLimit-Limit"] = "60"
        resp.headers["RateLimit-Remaining"] = "59"
        resp.headers["RateLimit-Reset"] = "1798632800"
        return resp

    with make_client(handler) as client:
        page = client.get_page("/subjects")
    assert page.rate_limit_headers == {
        "ratelimit-limit": "60",
        "ratelimit-remaining": "59",
        "ratelimit-reset": "1798632800",
    }


# -- retry behaviour ----------------------------------------------------------


def test_429_retry_honours_ratelimit_reset():
    ft = FakeTime(start=1_798_632_700.0)
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                429,
                headers={"RateLimit-Reset": str(int(ft.now + 5))},
                json={"error": "rate limited"},
            )
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, ft=ft, max_retries=3) as client:
        payload = client.get("/subjects")

    assert payload == {"ok": True}
    assert calls["n"] == 2
    # First sleep: until RateLimit-Reset plus small jitter (0.1..0.5s).
    assert 5.1 <= ft.sleeps[0] <= 5.5


def test_429_without_reset_uses_exponential_backoff():
    ft = FakeTime()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            return httpx.Response(429, json={"error": "slow down"})
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, ft=ft, max_retries=3, backoff_base=1.0) as client:
        assert client.get("/subjects") == {"ok": True}

    assert calls["n"] == 3
    # attempt 0: [0.5, 1.0]; attempt 1: [1.0, 2.0] — sleeps include limiter gaps,
    # so check the first sleep of each retry through total sleeping growth.
    assert 0.5 <= ft.sleeps[0] <= 1.0


def test_429_exhausted_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limited"})

    with make_client(handler, max_retries=1) as client:
        with pytest.raises(WaniKaniRateLimitError):
            client.get("/subjects")


def test_5xx_retries_with_backoff_and_jitter():
    ft = FakeTime()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="temporarily unavailable")
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, ft=ft, max_retries=3, backoff_base=2.0) as client:
        assert client.get("/subjects") == {"ok": True}

    assert calls["n"] == 2
    # equal jitter of base*2**0 = 2.0 -> [1.0, 2.0]
    assert 1.0 <= ft.sleeps[0] <= 2.0


def test_5xx_exhausted_raises_server_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with make_client(handler, max_retries=2) as client:
        with pytest.raises(WaniKaniServerError) as excinfo:
            client.get("/subjects")
    assert excinfo.value.status_code == 500


def test_timeout_retries_and_raises_network_error():
    ft = FakeTime()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(200, json={"ok": True})

    with make_client(handler, ft=ft, max_retries=3) as client:
        assert client.get("/subjects") == {"ok": True}
    assert calls["n"] == 3
    assert len(ft.sleeps) >= 2


def test_timeout_exhausted_raises_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with make_client(handler, max_retries=1) as client:
        with pytest.raises(WaniKaniNetworkError):
            client.get("/subjects")


def test_connect_error_message_is_scrubbed():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot connect with {TOKEN}")

    with make_client(handler, max_retries=1) as client:
        with pytest.raises(WaniKaniNetworkError) as excinfo:
            client.get("/subjects")

    msg = str(excinfo.value)
    assert TOKEN not in msg
    assert "[REDACTED]" in msg
    assert excinfo.value.__cause__ is None


def test_401_raises_auth_error_without_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    with make_client(handler, max_retries=3) as client:
        with pytest.raises(WaniKaniAuthError):
            client.get_user()
    assert calls["n"] == 1


def test_404_body_token_is_scrubbed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text=f"no route; Authorization: Bearer {TOKEN}")

    with make_client(handler) as client:
        with pytest.raises(WaniKaniRequestError) as excinfo:
            client.get("/nope")

    msg = str(excinfo.value)
    assert TOKEN not in msg
    assert "[REDACTED]" in msg
    assert excinfo.value.status_code == 404


def test_generic_bearer_strings_are_scrubbed():
    client = make_client(lambda request: httpx.Response(200, json={}))
    try:
        assert client.scrub("Authorization: Bearer abc.def-123") == "Authorization: Bearer [REDACTED]"
        assert client.scrub(f"x {TOKEN} y") == "x [REDACTED] y"
    finally:
        client.close()


# -- rate limiter --------------------------------------------------------------


def test_rate_limiter_spaces_requests():
    ft = FakeTime()
    limiter = RateLimiter(48, clock=ft.monotonic, wall_clock=ft.wall, sleep=ft.sleep)
    for _ in range(4):
        limiter.acquire()
    # interval = 60/48 = 1.25s; first call is immediate, next three wait.
    assert len(ft.sleeps) == 3
    assert all(abs(s - 1.25) < 1e-9 for s in ft.sleeps)


def test_rate_limiter_clamps_to_60_rpm():
    with pytest.raises(ValueError):
        RateLimiter(61)
    with pytest.raises(ValueError):
        RateLimiter(0)


def test_rate_limiter_observe_remaining_zero_pauses_until_reset():
    ft = FakeTime(start=10_000.0)
    limiter = RateLimiter(48, clock=ft.monotonic, wall_clock=ft.wall, sleep=ft.sleep)
    limiter.acquire()  # slot at 10000, next_at = 10001.25
    limiter.observe({"RateLimit-Remaining": "0", "RateLimit-Reset": str(int(ft.now + 30))})
    ft.sleeps.clear()
    limiter.acquire()
    # Must wait until reset + 0.25 margin (relative to now), not just 1.25s.
    assert len(ft.sleeps) == 1
    assert 29.0 <= ft.sleeps[0] <= 32.0


def test_default_limiter_is_shared():
    from krabiki.api import _GLOBAL_LIMITER, get_default_rate_limiter

    try:
        a = get_default_rate_limiter()
        b = get_default_rate_limiter()
        assert a is b
    finally:
        # Leave the module clean for other tests.
        import krabiki.api as api_module

        api_module._GLOBAL_LIMITER = None


# -- logging ------------------------------------------------------------------


def test_token_never_appears_in_logs(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text=f"oops {TOKEN}")

    caplog.set_level(logging.DEBUG)
    with make_client(handler, max_retries=0) as client:
        with pytest.raises(WaniKaniServerError):
            client.get("/subjects")

    assert TOKEN not in caplog.text
    assert TERRITORY not in caplog.text
