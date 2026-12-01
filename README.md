# Sweeparr

Sweeparr finds movies and series in your Radarr/Sonarr library that you already get on a
streaming service you pay for, so you can reclaim the disk space. It checks each title
against your active subscriptions (via JustWatch and TMDB), compares the quality you own with
what the service offers, and sorts everything into **Remove**, **Likely remove** and **Keep**.
Anything with missing or ambiguous data is **Keep**; nothing is deleted on a guess. Deletions
go only through the Radarr/Sonarr APIs, and only for rows you have confirmed.

## Install (Docker Compose)

```sh
docker build -t sweeparr .
cp docker-compose.example.yml docker-compose.yml   # adjust network name, PUID/PGID, TZ
docker compose up -d
```

Open `http://<host>:7979`. The image follows linuxserver-style conventions:

| Setting | Meaning |
| --- | --- |
| `PUID` / `PGID` | User/group the app runs as (default `1000`); `/config` is chowned to them |
| `TZ` | Timezone, e.g. `Asia/Jerusalem` |
| `/config` | Volume holding the SQLite database and settings |
| `7979` | Web UI and API port |

Behind a reverse proxy: the container runs uvicorn with `--no-proxy-headers`, and the
"local address bypass" authentication option is automatically disabled for any request that
carries proxy headers (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`, `X-Forwarded-Host`).
Use a normal login or the API key when proxying.

## Configuration

1. **Settings, Connect**: enter URL and API key for Radarr, Sonarr, Jellyfin and TMDB, and test each.
2. **Settings, Subscriptions**: tick the services you pay for, set whether UHD implies HDR for
   each, and set the Hebrew-subtitle default (yes / usually / unknown). Everything starts unticked.
3. Run a scan from Candidates (or let the schedule do it).

### Duplicates: mounting the movies folder

Duplicate copies (extra files of a movie that Radarr does not track) are deleted by Sweeparr
itself, one exact file at a time. They are never deleted through Jellyfin, because Jellyfin
removes an item's whole folder, and that folder also holds Radarr's file. Until the movies
folder is mounted, duplicates are still listed, but each copy shows "Media folder not mounted
in Sweeparr — see README" and cannot be deleted.

1. Mount your movies folder **read-write** into the Sweeparr container. Use the same path
   Jellyfin sees if you can, or any path you like (see `docker-compose.example.yml`):

   ```yaml
   volumes:
     - /srv/media/movies:/media/movies   # same path as in the Jellyfin container
   ```

2. In **Settings, General, Media path mappings**, add one row per library folder:
   - **Jellyfin path prefix**: the folder as Jellyfin reports it, e.g. `/media/movies` (or
     `D:\Media\Movies` for Jellyfin on Windows).
   - **Path inside Sweeparr**: where that folder is mounted in the Sweeparr container, e.g.
     `/media/movies`.

   Click **Test**. It checks that each folder exists and that Sweeparr can write to it (with
   your `PUID`/`PGID`).

Before deleting a copy, Sweeparr checks that:
- the path stays inside the mapped folder;
- it is a regular file, never a directory or symlink;
- its size matches what Jellyfin reports;
- it is not Radarr's current file.

If any check fails, the copy is skipped, and the reason is shown.

## Data caveats

1. **The JustWatch endpoint is unofficial** and may change or break without notice. Results are
   cached (7 days by default) and requests are throttled with backoff.
2. **Israel coverage gaps**: JustWatch currently lists no Disney+, yes+ or HOT offers for IL, so
   those services can only appear via TMDB and will show "quality unknown", which means the
   title is kept.
3. **No subtitle data for IL subscription offers**: JustWatch returns none, so Hebrew subtitles
   fall back to each service's default in Subscriptions (yes / usually / unknown). Set these
   carefully, since they decide whether a title is considered replaceable.

## Homepage widget

Authenticate with the `X-Api-Key` header (preferred over `?apikey=`, which ends up in logs).
The key is shown in Settings.

```yaml
- Sweeparr:
    icon: /icons/sweeparr.png
    href: http://sweeparr:7979
    widget:
      type: customapi
      url: http://sweeparr:7979/api/v1/widget
      headers:
        X-Api-Key: YOUR_API_KEY
      mappings:
        - field: removeCount
          label: Removable
        - field: reclaimableBytes
          label: Reclaimable
          format: bytes
        - field: likelyCount
          label: Likely
```

## First run checklist

These need the real stack and a browser, and have not been automated:

- [ ] `docker build -t sweeparr .` succeeds.
- [ ] `docker run -e PUID=1000 -e PGID=1000 -v ./config:/config -p 7979:7979 sweeparr`, then
      `curl localhost:7979/api/v1/system/status` returns `{"appName":"Sweeparr",...}` and
      `ls -n config` shows owner 1000.
- [ ] Connect all services, run a scan, hand-check 5 candidates on the streaming service
      (verdict correct), confirm one Likely remove, delete one Remove movie; verify in Radarr
      (unmonitored, no file), Jellyfin (gone after refresh) and the History row.
- [ ] Lighthouse PWA installability passes on Chrome mobile emulation (production build only;
      the service worker is not registered in dev).

## Development

Backend (Python 3.12+):

```sh
python -m venv backend/.venv
backend/.venv/Scripts/pip install -e "backend[dev]"      # Linux/macOS: backend/.venv/bin/pip
backend/.venv/Scripts/python -m pytest backend
SWEEPARR_CONFIG_DIR=./config backend/.venv/Scripts/python -m uvicorn sweeparr.main:create_app --factory --port 7979
```

Frontend (Node 20+):

```sh
cd frontend
npm ci
npm run dev      # Vite dev server
npm test         # vitest
npm run build    # type-check + production build into frontend/dist
```

PWA icons are generated by `python scripts/make_icons.py` (needs Pillow).
