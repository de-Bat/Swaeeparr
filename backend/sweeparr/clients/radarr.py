from dataclasses import dataclass
from datetime import UTC, datetime

from sweeparr.clients._base import ApiClient, PartialDeleteError
from sweeparr.http import UpstreamError


@dataclass
class RadarrMovie:
    id: int
    added: datetime | None  # naive UTC
    original_language: str | None  # lowercased Radarr originalLanguage.name, e.g. "hebrew"
    file_path: str | None  # Radarr movieFile.path


def _parse_added(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    return dt


class RadarrClient(ApiClient):
    service = "radarr"

    async def test(self) -> str:
        return (await self._call("GET", "/api/v3/system/status")).json().get("version") or ""

    async def movies_info(self) -> dict[int, RadarrMovie]:
        movies = (await self._call("GET", "/api/v3/movie")).json()
        info: dict[int, RadarrMovie] = {}
        for m in movies:
            if not (m.get("hasFile") and m.get("tmdbId")):
                continue
            language = (m.get("originalLanguage") or {}).get("name")
            file_path = (m.get("movieFile") or {}).get("path")
            info[m["tmdbId"]] = RadarrMovie(
                id=m["id"],
                added=_parse_added(m.get("added")),
                original_language=language.lower() if language else None,
                file_path=file_path or None,
            )
        return info

    async def movies_by_tmdb(self) -> dict[int, int]:
        return {k: v.id for k, v in (await self.movies_info()).items()}

    async def delete_files_and_unmonitor(self, movie_id: int, *, add_exclusion: bool) -> list[str]:
        """Unmonitor first (failure aborts before any delete), then files, then exclusion.

        A failure after the unmonitor raises PartialDeleteError carrying the completed actions.
        """
        exclusion = None
        if add_exclusion:  # read everything needed before the first destructive call
            movie = (await self._call("GET", f"/api/v3/movie/{movie_id}")).json()
            exclusion = {
                "tmdbId": movie["tmdbId"],
                "movieTitle": movie.get("title"),
                "movieYear": movie.get("year"),
            }

        await self._call(
            "PUT", "/api/v3/movie/editor", json={"movieIds": [movie_id], "monitored": False}
        )
        actions = ["Radarr: unmonitored"]
        deleted = gone = 0
        try:
            files = (
                await self._call("GET", "/api/v3/moviefile", params={"movieId": movie_id})
            ).json()
            if any(f.get("movieId") != movie_id for f in files):
                raise UpstreamError("radarr", 0, "file list not scoped to requested id")
            for f in files:
                try:
                    await self._call("DELETE", f"/api/v3/moviefile/{f['id']}")
                    deleted += 1
                except UpstreamError as exc:
                    if exc.status != 404:  # 404: already deleted (e.g. a retried timed-out call)
                        raise
                    gone += 1
            if not files:
                actions.append("Radarr: no files to delete")
            if deleted:
                actions.append(f"Radarr: deleted {deleted} file(s)")
            if gone:
                actions.append(f"Radarr: {gone} file(s) already gone")

            if exclusion is not None:
                await self._call("POST", "/api/v3/exclusions", json=exclusion)
                actions.append("Radarr: added import exclusion")
        except UpstreamError as exc:
            if deleted and not any("deleted" in a for a in actions):
                actions.append(f"Radarr: deleted {deleted} file(s)")
            raise PartialDeleteError(actions, exc) from exc
        return actions
