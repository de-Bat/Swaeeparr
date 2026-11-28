from sweeparr.clients._base import ApiClient


class RadarrClient(ApiClient):
    service = "radarr"

    async def test(self) -> str:
        return (await self._call("GET", "/api/v3/system/status")).json().get("version") or ""

    async def movies_by_tmdb(self) -> dict[int, int]:
        movies = (await self._call("GET", "/api/v3/movie")).json()
        return {m["tmdbId"]: m["id"] for m in movies if m.get("hasFile") and m.get("tmdbId")}

    async def delete_files_and_unmonitor(self, movie_id: int, *, add_exclusion: bool) -> list[str]:
        """Unmonitor first (failure aborts before any delete), then files, then exclusion."""
        movie = None
        if add_exclusion:  # read-only; needed for the exclusion body
            movie = (await self._call("GET", f"/api/v3/movie/{movie_id}")).json()

        await self._call(
            "PUT", "/api/v3/movie/editor", json={"movieIds": [movie_id], "monitored": False}
        )
        actions = ["Radarr: unmonitored"]

        files = (await self._call("GET", "/api/v3/moviefile", params={"movieId": movie_id})).json()
        for f in files:
            await self._call("DELETE", f"/api/v3/moviefile/{f['id']}")
        actions.append(
            f"Radarr: deleted {len(files)} file(s)" if files else "Radarr: no files to delete"
        )

        if movie is not None:
            await self._call(
                "POST",
                "/api/v3/exclusions",
                json={
                    "tmdbId": movie["tmdbId"],
                    "movieTitle": movie.get("title"),
                    "movieYear": movie.get("year"),
                },
            )
            actions.append("Radarr: added import exclusion")
        return actions
