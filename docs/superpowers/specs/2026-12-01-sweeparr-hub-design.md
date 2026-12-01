# Sweeparr hub — design

*2026-12-01. Builds on `2026-11-28-sweeparr-design.md` (v1). Phase 1 of 3.*

## Intent

The owner wants library and download cleanup handled by **proven, widely used apps**, with Sweeparr writing code only where no such app does the job. Sweeparr becomes the single place to see and control every opted-in cleanup tool: one combined dashboard, the same *arr look as v1, and each tool's settings edited from native Sweeparr screens.

Why: the owner trusts apps that are already proven in many installs more than new custom code. Sweeparr's own rules exist only to fill gaps those apps leave (streaming availability; Hebrew-subtitle age rule).

## Goals

1. **Combined dashboard** (new landing page): one card per opted-in tool plus Sweeparr itself, with totals.
2. **Opt-in per tool**: every external tool is off until the owner connects and enables it. Opting out hides it from the dashboard and stops all Sweeparr calls to it.
3. **Full control from Sweeparr (owner chose "level c", native screens "C1")**: for each supported tool, from Sweeparr:
   - see status, last run, result, version;
   - run it now;
   - enable/disable its jobs;
   - act on items it flagged (where the tool has items);
   - edit its settings on native arr-style Sweeparr pages.
4. **New Sweeparr rule — stale movies without Hebrew subtitles**: a movie in the library longer than X days with no Hebrew subtitles becomes a delete candidate.
5. **Duplicates finder** — same movie held more than once (different releases/resolutions) in the one Radarr library.
6. **Streaming availability badges** (Netflix, Disney+, Apple TV+ by default) on every title, informational.
7. Same *arr UI style as v1 (dark default, sidebar, cards, toolbar, mobile drawer, PWA).

## Phasing (owner: "leave complex services for later")

| Phase | Tools | Why this phase |
|---|---|---|
| **1 (this doc)** | Hub framework + dashboard, Hebrew-subtitle age rule, duplicates finder, streaming badges, **Cleanuparr**, **qbit_manage** | Both have API-key HTTP APIs and an on-demand run; settings are flat enough for native forms |
| 2 | **Maintainerr** | Most important library-cleanup tool, but its rule builder is complex to reproduce natively |
| 3 | **Jellysweep**, **Janitorr** | Jellysweep: no documented API. Janitorr: no API, config only in `application.yml` (needs shared volume + restart) |

Considered and dropped: **Reclaimerr** (still 0.1 beta — not proven), **Decluttarr** (superseded by Cleanuparr), **Swaparr/Huntarr** (overlaps Cleanuparr; not added unless the owner asks).

The framework in phase 1 must be built so phases 2–3 add an adapter + settings pages without touching the dashboard core.

## Non-goals

- Replacing any tool's own engine. Sweeparr never re-implements what a tool does; it calls the tool.
- Running or bundling the tools (owner runs their containers; Sweeparr only connects).
- Several instances of the same tool, or several Radarr/Sonarr (v1 decision stands).
- Plex/Emby.

## Anti-goals (failure even if it works)

- **Silently mis-saving a tool's settings** after the tool updates its format. (The main risk of C1 — see "Version guard".)
- Sweeparr enabling a destructive mode in a tool without the owner seeing it clearly (e.g. turning off dry run, qbit_manage destructive share-limit actions).
- Any Sweeparr rule deleting on a guess. Missing data = keep (v1 rule still holds, including the new subtitle rule).
- Showing totals that double-count a title flagged by two sources.

## Constraints

- Tool APIs are partly undocumented:
  - **Cleanuparr**: documented `GET /api/stats` (`X-Api-Key`, params `hours`, `includeEvents`, `includeStrikes`). Settings and job control are only used by its own web UI; the builder reads Cleanuparr's source for those routes.
  - **qbit_manage**: web API enabled with `QBT_WEB_SERVER=true` (default port 8080, 8181 in some templates); documented `/api/run-command` with `X-API-Key`; its web UI edits the YAML config, so a config read/write route exists — builder confirms paths from source.
- Tools update independently of Sweeparr.
- **No live instances available (owner):** the owner isn't running Cleanuparr or qbit_manage yet. Build against the **latest stable release** of each: routes and payloads taken from that release's source, fixtures hand-written from it (marked as such). A first-run checklist item in the README covers verifying against real instances.
- **Cleanuparr auth (owner decided):** if settings/job routes don't accept the API key, Sweeparr may store a Cleanuparr username + password (stored and masked like the existing connection API keys; v1 does not encrypt secrets at rest) and log in for a session/token. The Connect card shows the extra fields only when needed.
- **qbit_manage YAML comments (owner decided):** acceptable to lose comments/formatting when saving through qbit_manage's API. Sweeparr shows a one-time warning before the first save ("comments in config.yml will be removed").
- Same Docker/LAN deployment as v1; Sweeparr reaches each tool by URL.

## Approaches considered

**How tools plug in (owner chose A):**
- **A. Dashboard hub — chosen.** Each tool keeps its own job and its own deleting; Sweeparr reads and controls them and keeps its own approval-based deletes for its own rules.
- B. Sweeparr only tags, Maintainerr deletes everything. Rejected for now: makes Maintainerr mandatory, loses per-season delete, adds grace delay. Could return as an opt-in mode later.
- C. Sweeparr deletes for every tool. Rejected: rebuilds the deleting the proven tools already do.

**How much control (owner chose level c):** (a) on/off + run now + status; (b) plus per-item keep/delete; **(c) plus edit tool rules/settings — chosen.**

**How settings editing is built (owner chose C1):**
- **C1. Native arr-style settings pages per tool — chosen.** Most consistent look; most code; breaks when tools change format (mitigated by the version guard).
- C2. Embed each tool's own UI via a reverse proxy. Rejected by owner: look not consistent.
- C3. Auto-generated forms from each tool's settings JSON. Rejected: doesn't fit rule builders; uneven across tools.

## How it works

### Tool adapters (backend)

New package `backend/sweeparr/tools/`, one module per tool, each implementing a common interface (names are the builder's call):

| Capability | Meaning | Required |
|---|---|---|
| `test()` | reachability + version | yes |
| `status()` | running/idle, last run time, last result, dry-run on/off | yes |
| `summary(hours)` | numbers for the dashboard card (e.g. removed downloads, strikes, bytes freed) | yes |
| `run_now(job?)` | trigger a run / a specific command | yes |
| `set_enabled(job, on)` | enable/disable the tool's own job(s) | yes if tool supports |
| `items()` / `item_action(id, action)` | flagged items + keep/delete | only tools that flag library titles (none in phase 1 besides Sweeparr; Maintainerr in phase 2) |
| `get_settings()` / `put_settings(diff)` | settings for the native pages | yes |
| `supported_versions` | version range the adapter was written and tested against | yes |

Adapters use the v1 shared HTTP client (`clients/_base.py`, `http.py`): timeouts, retry/backoff, `UpstreamError`.

**Version guard (owner decided: middle strictness).** `supported_versions` = the major version the adapter was built against (e.g. `2.x`). On top of that, each adapter ships a recorded "settings shape" (field names + types from the version it was built on); every `get_settings()` compares the live payload's shape against it. Shape differs (field added, removed or retyped) or major version outside range → read-only. `test()`/`status()` read the tool version. Outside `supported_versions` → the card and settings pages go **read-only** with a banner "Cleanuparr 3.x not yet supported by this Sweeparr — edit in Cleanuparr". Run now / enable toggles still allowed only if the adapter marks them safe across versions. This is how C1 avoids silently mis-saving.

**Write safety.** `put_settings` sends only changed fields, re-reads after save, and shows a diff if the tool stored something different from what was sent. Settings that turn on destructive behaviour (dry run → off, qbit_manage destructive share-limit actions, delete-content options) need a confirm dialog naming the effect, like v1's delete confirm.

### Opt-in

- Settings → Connect gets one card per tool (URL + API key + Test), same pattern as v1, plus an **Enabled in Sweeparr** switch. All new tools default to off.
- "Enabled in Sweeparr" (opt-in) is separate from "tool's job enabled" (control). Opting out = Sweeparr stops polling and hides the tool; it does **not** change the tool's own settings.
- Stored in the existing `service`/`settings` tables or a new `tool` table (builder's call); API keys stored and masked like v1 connection keys.

### Dashboard (new page, becomes `/` landing)

```
┌ Dashboard ─────────────────────────────────────────── [Refresh] ┐
│ Reclaimable now 412 GB · Likely 88 GB · Freed (30d) 1.2 TB      │
├───────────────────┬───────────────────┬───────────────────────┤
│ Sweeparr          │ Cleanuparr   ● on │ qbit_manage      ● on │
│ Remove 23 · 412GB │ 7d: 41 removed    │ last run 03:00 ✓      │
│ Likely 6 ·  88GB  │ strikes 12        │ orphans 18 GB         │
│ last scan 02:00 ✓ │ DRY RUN           │ next run 09:00        │
│ [Scan] [Open]     │ [Run][⏸][⚙]       │ [Run][⏸][⚙]           │
└───────────────────┴───────────────────┴───────────────────────┘
│ Leaving soon / candidates (combined, deduplicated by title)     │
│ Poster · Title · Size · Sources (badges) · Reason · Actions     │
└─────────────────────────────────────────────────────────────────┘
```

- Cards: name, status dot, version, dry-run badge, 2–4 key numbers, last/next run, actions (Run now, pause/resume jobs, Settings ⚙ → native page). Error/unreachable/unsupported-version states shown on the card.
- "Freed (30d)" counts only library deletes recorded in Sweeparr History (designer's call); download-side tools show their own freed numbers on their cards.
- Totals: library-space numbers come only from library sources (Sweeparr in phase 1, Maintainerr later), deduplicated by title (TMDB/TVDB id, then Radarr/Sonarr id). Download-side tools (Cleanuparr, qbit_manage) report their own numbers on their cards, not added into "Reclaimable".
- Combined list: in phase 1 only Sweeparr rows (streaming rule + new subtitle rule); the source column and dedup logic exist so Maintainerr rows join in phase 2.
- Polling: dashboard data cached server-side; refreshed on page load / Refresh and on a schedule (default 5 min), not per-browser polling every tool.
- Mobile: cards stack, same drawer/sticky-bar behaviour as v1.

### Navigation

`Dashboard` added at the top of the sidebar. Settings gets a **Tools** group with one page per enabled tool (Settings → Tools → Cleanuparr, → qbit_manage). Existing pages unchanged.

### Native tool settings pages (C1)

Arr-style forms (sections, help text under each field, Save/Cancel bar, "unsaved changes" guard), generated by hand per tool, covering the tool's settings exposed by its API. Each page header shows tool version, supported range, and an "Open in <tool>" link as an escape hatch.

- **Cleanuparr**: general (dry run, schedules), queue cleaner, malware blocker, download cleaner, arr instance list, download clients, notifications — whatever its settings API exposes; builder maps from source.
- **qbit_manage**: config sections (settings, cat, tracker, nohardlinks, share_limits, recyclebin, orphaned, …) and command toggles; run-command dialog with the command flags. YAML round-trip must preserve sections Sweeparr doesn't render (edit-in-place, not regenerate).

### New rule: stale movies without Hebrew subtitles

- Applies to **movies only**.
- Condition: `added_to_library` older than **X days** (setting, default **30**) **and** no Hebrew subtitle locally.
  - "Added" = Radarr movie `added` date (my call: Radarr is the system of record; Jellyfin `DateCreated` as fallback).
  - "No Hebrew subtitle" = Jellyfin reports no Hebrew track (embedded or external, using v1's language-code matching, normalising he/heb/iw) **and** Bazarr, if connected, also reports Hebrew missing. If Bazarr disagrees (says present) → keep. If Jellyfin has no stream data for the movie → keep, even if Bazarr says missing (designer's call: Jellyfin is the primary source; missing data = keep).
- **Hebrew-language exemption (owner decided):** skip the movie when its original language (Radarr) or any local audio track (Jellyfin) is Hebrew. Keep reason "Hebrew-language movie". Original language unknown and no audio-language data → keep.
- Verdict: **Remove** with reason "no Hebrew subtitles after N days" — goes through the same v1 approval + Radarr delete flow, History, never-suggest pin.
- Independent of streaming: a movie can be a candidate from either rule; both reasons shown if both apply.
- Setting lives in Settings → Rules: on/off (default **off**), X days.
- Settings → Rules also gets this explanation: "Bazarr has had X days to find subtitles."

### Duplicates finder (owner decided)

No proven Jellyfin duplicate tool exists (Cleanarr is Plex-only and stale; duplicatearr, JellEmPlex Dedupe, Analysarr are early/little used), so this is native Sweeparr code.

**Scope (owner):** the same movie held more than once **within the one Radarr library** — different releases or resolutions of the same title. Radarr tracks exactly one file per movie, so every extra copy is a file Radarr does not track (a second file in the movie folder, or a second Jellyfin item/version for the same TMDB id). Movies only. Single Radarr, as in v1.

**Detection:** group Jellyfin movie media sources/items by TMDB id (IMDb id fallback). More than one copy → duplicate group. Mark which copy is the Radarr-tracked file (match by path against Radarr's `movieFile.path`).

**Which copy to keep (suggested):** best resolution → HDR/DV over SDR → has Hebrew subtitles → larger file. The owner can switch which copy is kept per movie.

**Delete path:**
- Only **untracked** copies are deletable. **Owner decided (2026-12-01): Sweeparr deletes the exact file itself, not through Jellyfin.** Reason: Jellyfin deletes an item's whole containing folder when the movie isn't in a mixed folder (the normal Radarr layout), which would also remove Radarr's file. Requirements:
  - The movies folder is mounted read-write into the Sweeparr container, and Settings → General has **media path mappings** (`Jellyfin path prefix` → `path inside Sweeparr`), with a Test that checks the mapped folder exists and is writable.
  - Before deleting: the Jellyfin path maps to a local path under a configured mapping root (resolved, no `..` escape), it is a regular file (never a directory), its size equals the copy's size, and it is not Radarr's fresh `movieFile.path` (compared with the same path matcher as the scan). Any check failing → skipped with the reason.
  - Deletes only that one file (`os.remove`), then one Jellyfin library refresh.
  - No mapping configured / not mounted → copies show "Media folder not mounted in Sweeparr — see README" and are not deletable; duplicates still listed.
- If the copy to keep is an **untracked** one (better than Radarr's file), Sweeparr does not delete the Radarr-tracked file (Radarr would re-grab it). Instead the row says "Better copy isn't managed by Radarr — import it in Radarr (Manual Import), then rescan", with a link to the movie in Radarr. After import, the old file becomes the untracked extra and is offered for delete.
- Never delete the last copy: the delete endpoint re-checks right before deleting that the kept copy still exists and is still the Radarr-tracked file.
- After delete: Jellyfin library refresh, History row (as v1).

**UI:** candidates gain a **Duplicate** reason ("2 copies: 2160p HDR (kept, Radarr) · 1080p extra, 14 GB"). Same approval flow, History, never-suggest pin. Dashboard Sweeparr card shows duplicates count + GB. Candidates page gets a "Duplicates" filter. Per-movie detail lists every copy with quality, path, tracked/untracked, and a "Keep this one" action.

### Streaming badges (owner decided: info everywhere)

- Every title in Dashboard, Library and candidate lists (and items from other tools in phase 2) shows badges for streaming services that carry it in IL, from the same JustWatch/TMDB data and cache v1 uses.
- **Informational only.** Only services ticked as *subscribed* count for the v1 streaming delete rule — unchanged.
- Settings → Subscriptions gets a "Show badge" column per service; default on for Netflix, Disney+, Apple TV+ (others off). Disney+ comes only via TMDB in IL, so its badge has no quality info (shown as service logo only).
- Badges need availability lookups for titles that aren't otherwise candidates; these go through the same throttle/cache, so the first scan after enabling takes longer.

### Scans & scheduler

- Sweeparr's nightly scan also evaluates the subtitle rule (same pass; no extra Jellyfin calls beyond what v1 already reads, plus Radarr `added`).
- New scheduled task "Refresh tools" (default every 5 min) in System → Tasks, fetching status/summary for enabled tools.

### API

New `/api/v1/tools/...` routes (list, status, summary, run, enable/disable job, settings get/put) and `/api/v1/dashboard`. Widget endpoint gains optional totals per tool. Same auth as v1.

### History

Tool actions taken from Sweeparr (run now, enable/disable, settings saved, item actions) are written to History with the tool name, alongside v1 delete rows. History gets a source filter.

## Left to the builder

- Exact Cleanuparr and qbit_manage routes for settings/job control (read their source; record the version used as the adapter's supported range).
- Table/schema for tools; adapter interface names; how dashboard caching is stored.
- Exact numbers on each card, picked from what each tool's API returns.
- Field-by-field layout of each settings page.
- Test strategy (fixtures recorded from real tool responses, like v1's JustWatch fixtures).
