import logging

from sweeparr.clients._base import ApiClient

log = logging.getLogger(__name__)


class BazarrClient(ApiClient):
    service = "bazarr"

    async def test(self) -> str:
        resp = await self._call("GET", "/api/system/status")
        return (resp.json().get("data") or {}).get("bazarr_version") or ""

    async def has_subs(self, kind: str, arr_id: int, lang: str = "he") -> bool | None:
        """Display-only: True/False if Bazarr reports on the item, None on any error/unknown shape."""
        try:
            if kind == "movie":
                resp = await self._call("GET", "/api/movies", params={"radarrid[]": arr_id})
            else:
                resp = await self._call("GET", "/api/episodes", params={"seriesid[]": arr_id})
            items = resp.json().get("data")
            if not isinstance(items, list) or not items:
                return None
            return all(any(s.get("code2") == lang for s in item["subtitles"]) for item in items)
        except Exception as exc:  # never raises: purely informational
            log.debug("bazarr has_subs failed: %s", exc)
            return None
