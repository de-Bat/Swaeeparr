from sweeparr.clients._base import ApiClient
from sweeparr.http import UpstreamError


class JellyseerrClient(ApiClient):
    service = "jellyseerr"

    async def test(self) -> str:
        return (await self._call("GET", "/api/v1/status")).json().get("version") or ""

    async def clear_request(self, kind: str, tmdb_id: int) -> bool:
        """Delete the media entry (and its requests). False if Jellyseerr has none."""
        path = f"/api/v1/{'movie' if kind == 'movie' else 'tv'}/{tmdb_id}"
        try:
            info = (await self._call("GET", path)).json()
        except UpstreamError as exc:
            if exc.status == 404:  # Jellyseerr doesn't know the title: nothing to clear
                return False
            raise
        media = info.get("mediaInfo")
        if not media or media.get("id") is None:
            return False
        await self._call("DELETE", f"/api/v1/media/{media['id']}")
        return True
