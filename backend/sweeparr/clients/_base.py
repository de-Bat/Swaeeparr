import httpx

from sweeparr.http import UpstreamError, request_with_backoff


class ApiClient:
    """Shared plumbing for the X-Api-Key services (no throttle)."""

    service = "api"

    def __init__(self, http: httpx.AsyncClient, url: str, api_key: str):
        self._http = http
        self._url = url.rstrip("/")
        self._headers = {"X-Api-Key": api_key}

    async def _call(self, method: str, path: str, *, json=None, params=None) -> httpx.Response:
        resp = await request_with_backoff(
            self._http,
            method,
            self._url + path,
            throttle=None,
            service=self.service,
            headers=self._headers,
            json=json,
            params=params,
        )
        if resp.status_code >= 300 and resp.status_code != 304:
            raise UpstreamError(self.service, resp.status_code, resp.text[:200])
        return resp


class PartialDeleteError(UpstreamError):
    """A destructive step failed after the unmonitor succeeded; `actions` is what completed."""

    def __init__(self, actions: list[str], cause: UpstreamError):
        super().__init__(cause.service, cause.status, cause.message)
        self.actions = actions
        self.cause = cause
