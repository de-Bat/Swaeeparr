import asyncio
import math
import time

import httpx

RETRY_DELAYS = (1.0, 2.0, 4.0)
_RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER = 60.0


class UpstreamError(Exception):
    def __init__(self, service: str, status: int, message: str):
        super().__init__(f"{service}: HTTP {status}: {message}")
        self.service = service
        self.status = status
        self.message = message


class Throttle:
    """Spaces calls at least 1/rate_per_sec apart. The first call is immediate."""

    def __init__(self, rate_per_sec: float):
        self._interval = 1.0 / rate_per_sec
        self._next_at = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self._next_at - now
            if delay > 0:
                await asyncio.sleep(delay)
                now = time.monotonic()
            self._next_at = now + self._interval


async def _sleep(seconds: float) -> None:  # indirection so tests can skip real waits
    await asyncio.sleep(seconds)


def _retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return None  # caller falls back to the default backoff
    return min(value, MAX_RETRY_AFTER)


async def request_with_backoff(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    throttle: Throttle | None,
    service: str = "http",
    **kw,
) -> httpx.Response:
    """Send a request, retrying 429/5xx/transport errors at 1s/2s/4s (max 3 retries)."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        if throttle is not None:
            await throttle.wait()
        try:
            resp = await client.request(method, url, **kw)
        except httpx.TransportError as exc:
            status, message, retry_after = 0, f"{type(exc).__name__}: {exc}", None
        else:
            if resp.status_code not in _RETRY_STATUSES:
                return resp
            status, message, retry_after = resp.status_code, resp.reason_phrase, _retry_after(resp)
        if attempt == len(RETRY_DELAYS):
            raise UpstreamError(service, status, message)
        delay = RETRY_DELAYS[attempt]
        await _sleep(retry_after if retry_after is not None else delay)
    raise AssertionError("unreachable")
