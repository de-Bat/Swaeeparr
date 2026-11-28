from sweeparr.clients._base import ApiClient, PartialDeleteError
from sweeparr.http import UpstreamError


class SonarrClient(ApiClient):
    service = "sonarr"

    async def test(self) -> str:
        return (await self._call("GET", "/api/v3/system/status")).json().get("version") or ""

    async def series_by_tvdb(self) -> dict[int, int]:
        series = (await self._call("GET", "/api/v3/series")).json()
        return {s["tvdbId"]: s["id"] for s in series if s.get("tvdbId")}

    async def _series(self, series_id: int) -> dict:
        return (await self._call("GET", f"/api/v3/series/{series_id}")).json()

    async def _episode_files(self, series_id: int) -> list[dict]:
        resp = await self._call("GET", "/api/v3/episodefile", params={"seriesId": series_id})
        files = resp.json()
        if any(f.get("seriesId") != series_id for f in files):
            raise UpstreamError("sonarr", 0, "file list not scoped to requested id")
        return files

    async def seasons_with_files(self, series_id: int) -> set[int]:
        return {f["seasonNumber"] for f in await self._episode_files(series_id)}

    async def _delete_files(self, file_ids: list[int]) -> str:
        if not file_ids:
            return "Sonarr: no files to delete"
        try:
            await self._call(
                "DELETE", "/api/v3/episodefile/bulk", json={"episodeFileIds": file_ids}
            )
        except UpstreamError as exc:
            if exc.status != 404:  # 404: already deleted (e.g. a retried timed-out call)
                raise
            return f"Sonarr: {len(file_ids)} file(s) already gone"
        return f"Sonarr: deleted {len(file_ids)} file(s)"

    async def delete_season(self, series_id: int, season: int) -> list[str]:
        """Unmonitor the season (flag + its episodes), delete its files. Series stays monitored."""
        series = await self._series(series_id)
        for s in series.get("seasons") or []:
            if s.get("seasonNumber") == season:
                s["monitored"] = False
        await self._call("PUT", f"/api/v3/series/{series_id}", json=series)
        actions = [f"Sonarr: unmonitored season {season}"]

        try:
            episodes = (
                await self._call(
                    "GET", "/api/v3/episode", params={"seriesId": series_id, "seasonNumber": season}
                )
            ).json()
            episode_ids = [e["id"] for e in episodes]
            if episode_ids:
                await self._call(
                    "PUT",
                    "/api/v3/episode/monitor",
                    json={"episodeIds": episode_ids, "monitored": False},
                )
            files = [
                f["id"]
                for f in await self._episode_files(series_id)
                if f.get("seasonNumber") == season
            ]
            actions.append(await self._delete_files(files))
        except UpstreamError as exc:
            raise PartialDeleteError(actions, exc) from exc
        return actions

    async def delete_series(self, series_id: int, *, add_exclusion: bool) -> list[str]:
        """Unmonitor series and all seasons, delete all files, optionally exclude."""
        series = await self._series(series_id)
        exclusion = {"tvdbId": series.get("tvdbId"), "title": series.get("title")}
        if add_exclusion and exclusion["tvdbId"] is None:  # fail before anything changes
            raise UpstreamError("sonarr", 0, f"series {series_id} has no tvdbId")
        series["monitored"] = False
        for s in series.get("seasons") or []:
            s["monitored"] = False
        await self._call("PUT", f"/api/v3/series/{series_id}", json=series)
        actions = ["Sonarr: unmonitored series"]

        try:
            files = [f["id"] for f in await self._episode_files(series_id)]
            actions.append(await self._delete_files(files))
            if add_exclusion:
                await self._call("POST", "/api/v3/importlistexclusion", json=exclusion)
                actions.append("Sonarr: added import exclusion")
        except UpstreamError as exc:
            raise PartialDeleteError(actions, exc) from exc
        return actions
