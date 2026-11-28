# Sweeparr — design

*2026-11-28. Approved name: Sweeparr (alternatives considered: Elsewherr, Offloadarr, Roomarr, Shedarr; Trimarr taken).*

## Intent

Free disk space on a self-hosted Jellyfin library in Israel by finding movies and TV shows the owner already gets through a streaming subscription. A title counts as safe to remove only when the streaming copy is **as good as the local one** and has **Hebrew subtitles**. The tool recommends removals; the owner approves each one; deletion goes through Radarr/Sonarr so nothing gets re-downloaded.

Why build it: existing cleanup tools (Maintainerr, Janitorr) have no streaming-availability rules. Deleterr has JustWatch rules but is Plex-centred. None of them compare quality or subtitle language.

## Goals

- Rank removal candidates by GB freed.
- Compare local vs streaming on **resolution / HDR** and **Hebrew subtitles**.
- Show how sure each verdict is: ✅ verified / ⚠️ assumed / ❓ unknown.
- Delete via Radarr/Sonarr (delete files + unmonitor, optional add import-list exclusion). TV: whole series or per season.
- Look and behave like an *arr app: same visual language, same settings patterns, same Docker conventions.
- Work well on a phone.

## Non-goals

- Logging in to streaming services or scraping their sites.
- Watch-history rules (Maintainerr/Janitorr already do that).
- Automatic deletion without approval (v1).
- Countries other than Israel or subtitle languages other than Hebrew as first-class features. Country and language are config values, but only IL/Hebrew gets tested.

## Anti-goals (failure even if it works)

- Deleting a title on a guess. Missing data means **keep**, never remove.
- Deleting something the streaming copy is worse than (4K HDR local vs HD stream).
- Deleting files behind Radarr/Sonarr's back, so they get grabbed again.
- Hammering JustWatch until the IP gets blocked.

## Constraints

- **No official, public per-title API for Israel with subtitle data.**
  - JustWatch (justwatch.com/il) covers IL and has SD/HD/4K per offer. Subtitle/audio languages are sometimes present, often empty. Access is through their unofficial GraphQL endpoint, which can change or rate-limit.
  - TMDB watch providers (region IL): official and free, but provider-only. No quality, no subtitles, sometimes missing.
  - Streaming Availability API (Movie of the Night): Israel support unconfirmed.
- IL services to support out of the box: Netflix, Disney+, Apple TV+, Prime Video, HBO Max, yes+, HOT (exact provider IDs come from the JustWatch/TMDB IL provider list at runtime).
- Runs in Docker next to an existing arr stack, usually on the same host or LAN.

## Approaches considered

- **A. Standalone Docker service with web UI** — **chosen.** Full control over matching rules, review flow and the arr look. Most work.
- B. Cron script + Jellyfin "Stream instead" collection and an HTML report. Half the work, no review UI; rejected because the owner wants an app that fits the stack and works on mobile.
- C. Extend Deleterr. Plex/Tautulli-centred; quality and subtitle comparison would fight its design. Rejected.

## How it works

### Integrations (Settings → Connect, *arr style: URL + API key + "Test" button)

| Service | Required | Used for |
|---|---|---|
| Jellyfin | yes | Library items, TMDB/TVDB/IMDb IDs, media streams (resolution, HDR, audio, subtitle tracks), file size, play count / last played (shown only, not a rule) |
| Radarr | yes for movies | Map movie ↔ file, delete files, unmonitor, import-list exclusion |
| Sonarr | yes for TV | Map series/season ↔ files, delete, unmonitor |
| JustWatch | built in, no key | IL offers: provider, monetisation type (flatrate only counts), presentation (SD/HD/4K), subtitle/audio languages when present |
| TMDB | optional key | Fallback provider list for IL; ID matching |
| Jellyseerr | optional | Clear the old request on delete so it can be requested again |
| Bazarr | optional | Show whether local Hebrew subs exist when Jellyfin doesn't see them (external subs) |

### Subscriptions

Settings → Subscriptions: owner ticks which IL services they pay for and, per service, sets the **Hebrew subtitle default** used when an offer has no subtitle data: `yes` / `usually` / `unknown`. Seeded with sensible defaults; owner can override.

### Matching rule, per title (TV: per season)

1. Find flatrate offers in IL on a subscribed service. None → not a candidate.
2. **Quality:** stream presentation must be ≥ local resolution. Unknown presentation → ❓.
   **HDR (owner decided):** JustWatch rarely reports HDR. Per-service setting "4K implies HDR", default **on** for Netflix, Disney+, Apple TV+ and **off** for the rest. Local HDR/DV + 4K offer on a "4K implies HDR" service → passes, marked ⚠️ assumed. Local HDR/DV + offer explicitly HDR → ✅. Otherwise → keep ("quality loss").
3. **Hebrew subs (owner decided):** offer lists Hebrew → ✅. Offer has no subtitle data → service default: `yes` → ✅, `usually` → ⚠️ assumed, `unknown` → ❓. Offer has subtitle data without Hebrew → keep.
4. TV: a season counts only if the service carries that season.
5. Verdict: **Remove** (all ✅), **Likely remove** (some ⚠️), **Keep** (fails a rule or anything ❓). Keep reason always shown.

**Likely remove can't be deleted directly (owner decided).** Each ⚠️ row has a "Confirm" action: the owner checks the stream (deep link to the service) and confirms. That stores a per-title override, and the row becomes **Remove** (✅, "confirmed by you"). Only Remove rows can be selected for delete. "Reclaimable GB" in the API/widget counts Remove rows only, with Likely remove reported as a separate number.

**One instance each (owner decided):** a single Radarr and a single Sonarr. If Jellyfin holds several versions of one movie, local quality = the best version, and delete removes all of them through Radarr.

Owner can also pin a title "Never suggest" (stored locally) — like an exclusion list.

### Scans

- Nightly scheduled scan (time configurable) + "Scan now" button, shown under System → Tasks like the arr apps.
- JustWatch lookups cached in SQLite with TTL (default 7 days), throttled (default ~1 req/sec, configurable), backoff on errors. Catalog changes, so a candidate is re-checked right before delete.

### Deleting

From the candidate list: select rows → "Delete selected" → confirm dialog showing total GB and the titles → Radarr/Sonarr delete files + unmonitor (+ exclusion if enabled) → Jellyseerr request cleared if connected → Jellyfin library refresh. **TV (designer's call):** candidates grouped per series, with per-season rows inside. Deleting seasons deletes those seasons' files and unmonitors only those seasons; the series stays monitored so future seasons still download. If the show is ended and every season is on a subscribed service, offer "whole series" delete: delete all, unmonitor series, optional Sonarr import-list exclusion.

Every action written to a History page (title, size, service it went to, date). No undo for deleted files; the confirm dialog says so.

### UI — *arr look and feel

- Same structure as Sonarr/Radarr: dark theme by default (light available), left sidebar (Candidates, Library, History, Settings, System), top bar with search, page toolbar with view toggles (Table / Posters), sort, filter.
- Accent colour of its own in the arr family (Sonarr blue, Radarr yellow — pick a distinct one, e.g. teal).
- Candidates page: poster, title, year, size, local quality badge, stream badges (service logo + SD/HD/4K + Hebrew-sub icon with ✅/⚠️/❓), verdict, reason. Footer shows "Selected: N titles, X GB".
- Library page: every item with its status, so the owner can see why something isn't a candidate.
- Settings pages follow arr patterns: Connect cards with Test, Subscriptions, Rules (thresholds, HDR strictness, exclusion behaviour), General (port, auth, API key, scan schedule, cache TTL).
- **Mobile:** sidebar collapses to a hamburger drawer; Table view becomes stacked cards; selection by tapping cards; sticky bottom bar with "N selected · X GB · Delete"; touch targets ≥ 44px. Installable as a PWA.

### Packaging (arr conventions)

- Docker image, one container. `/config` volume (SQLite + settings), env `PUID`, `PGID`, `TZ`. Default port in the arr range (e.g. 8686 is Lidarr; pick a free one such as 7979).
- Auth: Forms login like the arr apps (option to disable for local addresses), plus an API key.
- Own REST API (`/api/v1/...`) so Homepage/Homarr widgets can show "reclaimable GB".
- Optional notification (Discord/webhook/ntfy) when a scan finds new candidates — nice to have.

## Stack (builder's call, stated)

Python + FastAPI backend, SQLite, APScheduler for jobs; React + Vite + TypeScript SPA with CSS modules matching the arr look (Sonarr/Radarr are React too, so their visual patterns translate directly). Builder may change this if there's a strong reason.

## Left to the builder

- Exact JustWatch GraphQL queries and how to match Jellyfin items to JustWatch entries (TMDB/IMDb ID first, title+year fallback).
- Schema, folder layout, test strategy.
- Exact accent colour, icons, service logos source.
- Rate-limit numbers and cache TTL defaults within the limits above.
