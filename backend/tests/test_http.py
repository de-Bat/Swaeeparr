import time

import httpx
import pytest
import respx

import sweeparr.http as http_mod
from sweeparr.http import Throttle, UpstreamError, request_with_backoff

URL = "https://example.test/x"


@pytest.fixture
def sleeps(monkeypatch):
    calls: list[float] = []

    async def fake(seconds):
        calls.append(seconds)

    monkeypatch.setattr(http_mod, "_sleep", fake)
    return calls


@respx.mock
async def test_backoff_retries_then_succeeds(sleeps):
    route = respx.get(URL).mock(
        side_effect=[httpx.Response(429), httpx.Response(429), httpx.Response(200, json={"ok": 1})]
    )
    async with httpx.AsyncClient() as c:
        resp = await request_with_backoff(c, "GET", URL, throttle=None)
    assert resp.status_code == 200
    assert route.call_count == 3
    assert sleeps == [1.0, 2.0]


@respx.mock
async def test_backoff_gives_up_raises_upstream_error(sleeps):
    route = respx.get(URL).mock(return_value=httpx.Response(503))
    async with httpx.AsyncClient() as c:
        with pytest.raises(UpstreamError) as ei:
            await request_with_backoff(c, "GET", URL, throttle=None, service="justwatch")
    assert route.call_count == 4
    assert sleeps == [1.0, 2.0, 4.0]
    assert ei.value.service == "justwatch"
    assert ei.value.status == 503


@respx.mock
async def test_backoff_honours_retry_after(sleeps):
    respx.get(URL).mock(
        side_effect=[httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)]
    )
    async with httpx.AsyncClient() as c:
        await request_with_backoff(c, "GET", URL, throttle=None)
    assert sleeps == [7.0]


@respx.mock
@pytest.mark.parametrize(
    ("header", "expected"),
    [("inf", 1.0), ("nan", 1.0), ("-5", 1.0), ("3600", 60.0), ("0", 0.0)],
)
async def test_retry_after_is_finite_and_clamped(sleeps, header, expected):
    respx.get(URL).mock(
        side_effect=[httpx.Response(429, headers={"Retry-After": header}), httpx.Response(200)]
    )
    async with httpx.AsyncClient() as c:
        await request_with_backoff(c, "GET", URL, throttle=None)
    assert sleeps == [expected]


@respx.mock
async def test_client_error_not_retried(sleeps):
    route = respx.get(URL).mock(return_value=httpx.Response(404))
    async with httpx.AsyncClient() as c:
        resp = await request_with_backoff(c, "GET", URL, throttle=None)
    assert resp.status_code == 404
    assert route.call_count == 1
    assert sleeps == []


async def test_throttle_spaces_calls():
    t = Throttle(10)
    start = time.monotonic()
    for _ in range(3):
        await t.wait()
    assert time.monotonic() - start >= 0.18
