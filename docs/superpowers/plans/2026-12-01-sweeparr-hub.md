# Sweeparr Hub (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn Sweeparr into a cleanup hub: combined dashboard, opt-in control of Cleanuparr and qbit_manage with native settings pages, a Hebrew-subtitle age rule, a duplicates finder, and informational streaming badges.

**Architecture:** Backend gains a `tools/` package (one adapter per external tool behind a common `ToolAdapter` protocol, with a version + settings-shape guard), a pure `duplicates.py` module, and a second rule in `rules.py`. Scan stores which rules matched (`Unit.rules_json`) and every movie copy (`Copy` table); the deleter re-checks by rule. Frontend adds a Dashboard landing page, tool cards on Connect, per-tool settings pages under Settings → Tools, and duplicates/badges on Candidates/Library.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2 (SQLite), APScheduler 3, httpx, pytest; React 18 + Vite + TypeScript, TanStack Query, CSS modules, vitest + Testing Library. Optional new backend dep: `ruamel.yaml` only if qbit_manage's API turns out to exchange raw YAML (Task 11 decides).

**Spec:** `docs/superpowers/specs/2026-12-01-sweeparr-hub-design.md` (builds on `docs/superpowers/specs/2026-11-28-sweeparr-design.md`).

## Global Constraints

- Missing or ambiguous data = **keep**; nothing is deleted on a guess (applies to the subtitle rule and duplicates).
- Every external tool is **off by default** ("Enabled in Sweeparr" = false). Opting out stops all calls and hides the tool; it never changes the tool's own settings.
- Version guard: `supported_major` per adapter + recorded settings shape; mismatch on either → read-only (`writable: false`).
- Settings writes send only changed fields, re-read after save, report any field the tool stored differently.
- Destructive settings changes (dry run off, qbit_manage destructive share-limit actions, delete-content options) require a confirm dialog naming the effect.
- Subtitle rule: movies only; default **off**; default X = **30** days; age from Radarr `added`, fallback Jellyfin `DateCreated`; Hebrew codes `he`, `iw`, `heb`; Hebrew-language movies (Radarr original language or any local audio track Hebrew) exempt.
- Duplicates: movies only; single Radarr; only **untracked** copies are deletable, via Jellyfin; keep order = resolution → HDR/DV → Hebrew subs → larger size.
- Badges: default shown for Netflix, Disney+, Apple TV+; informational only (only `subscribed` services count for deletes).
- "Freed (30d)" = sum of Sweeparr History `size_bytes` with `source == "sweeparr"` in last 30 days.
- Tool status refresh job: every **5 min**, server-side cache.
- Secrets (tool API keys, Cleanuparr username/password) stored like v1 connection keys (plain in SQLite) and returned masked as `"********"`.
- Keep v1 arr look: reuse `Candidates.module.css`, `Settings.module.css`, `SaveToolbar`, `useDraft`, `ConfirmDialog`, `Badge`.
- Backend tests run from `backend/`: `.venv/Scripts/python -m pytest`. Frontend: `cd frontend && npm test`.

## Review Focus

1. **Existing database from v1** (columns missing on `service`, `unit`, `history`) must upgrade in place on startup without data loss — Task 1 test opens a DB created by the v1 schema.
2. **Jellyfin item with merged versions where Radarr's file path differs in case/slashes** (Windows/Docker path mapping) — tracked-copy match must normalise; no match → no copy is marked tracked → group shows "can't determine Radarr's copy" and nothing is deletable. Test in Task 7.
3. **Tool unreachable / returns HTML login page / 401** — card shows error state, settings page read-only, dashboard still renders other cards. Test in Task 9 (`status()` failure isolation) and Task 12.
4. **Deleting the copy marked "keep" or the Radarr-tracked copy** via crafted API call — endpoint refuses. Test in Task 7.
5. **Subtitle rule while Bazarr is down** — Bazarr connected but erroring (returns None) → Hebrew subtitles unknown → keep, never fall back to Jellyfin alone. Test in Task 4.

---

## File Structure

Backend (`backend/sweeparr/`):
- `db.py` — add `ensure_columns(engine)` migration helper.
- `models.py` — new columns + `Copy` model.
- `domain.py` — `LocalMedia.audio_langs`, `CopyInfo`, `SubtitleAgeInput`.
- `clients/jellyfin.py` — per-version copies, audio langs, `DateCreated`, `movie_item()`, `delete_item()`, `can_delete()`.
- `clients/radarr.py` — `movies_info()`.
- `rules.py` — `evaluate_subtitle_age()`, `combine()`.
- `duplicates.py` (new) — pure grouping/keep logic.
- `scan.py` — wire subtitle rule, rules_json, copies.
- `deleter.py` — rule-aware re-check; `delete_copies()`.
- `tools/__init__.py` (new) — registry `TOOLS`.
- `tools/base.py` (new) — `ToolAdapter` protocol, `ToolStatus`, `ToolSummary`, `SettingsResult`, shape guard, `ToolConfig` storage.
- `tools/cleanuparr.py`, `tools/qbit_manage.py` (new).
- `api/tools.py`, `api/dashboard.py`, `api/duplicates.py` (new); `api/settings.py`, `api/candidates.py`, `api/history.py`, `api/schemas.py`, `api/widget.py` (modify).
- `scheduler.py` — tool refresh job.
- `main.py` — register routers, run migration.

Frontend (`frontend/src/`):
- `pages/Dashboard.tsx` + test, `dashboard/ToolCard.tsx` + css.
- `pages/settings/tools/CleanuparrSettings.tsx`, `QbitManageSettings.tsx`, `ToolSettingsShell.tsx` + tests.
- `pages/settings/Connect.tsx`, `Subscriptions.tsx`, `Rules.tsx` (modify).
- `candidates/Duplicates.tsx` + test; `components/StreamBadges.tsx` + test.
- `layout/nav.ts`, `App.tsx` (modify).

---

### Task 1: Schema migration + new columns and `Copy` table

**Files:**
- Modify: `backend/sweeparr/db.py`, `backend/sweeparr/models.py`
- Test: `backend/tests/test_db_migration.py`

**Interfaces:**
- Produces:
  - `ensure_columns(engine: Engine) -> list[str]` — for every mapped table, `ALTER TABLE ADD COLUMN` any column missing in SQLite (using the column's server-side default rendered from the model default); returns `"table.column"` added. Called inside `init_db` after `create_all`.
  - `Service.show_badge: bool` (default False; seeded True for `netflix`, `disney_plus`, `apple_tv_plus` by `seed_services` only when the column was just added or the row is new).
  - `Unit.rules_json: list[str] | None` (matched rule names, e.g. `["streaming"]`, `["subtitles"]`, `["streaming","subtitles"]`).
  - `History.source: str` (default `"sweeparr"`), `History.kind: str` (default `"delete"`; values `delete`, `tool_run`, `tool_toggle`, `tool_settings`, `duplicate_delete`).
  - `Copy` table: `id`, `title_id` (FK title), `jellyfin_item_id: str`, `path: str`, `res: int`, `hdr: bool`, `hebrew_subs: bool`, `size_bytes: int`, `tracked: bool`, `keep: bool`, `keep_by_user: bool`.

- [ ] **Step 1: Write failing tests**

```python
def test_v1_database_upgrades_in_place(tmp_path):
    # create v1-shaped tables with raw SQL (service without show_badge, unit without rules_json,
    # history without source/kind), insert one row each, then:
    init_db(tmp_path / "s.db")
    with get_session() as s:
        assert s.get(Service, "netflix_row_id").show_badge is False  # existing row keeps default
        assert s.scalars(select(History)).one().source == "sweeparr"
        assert s.scalars(select(Unit)).one().rules_json is None

def test_ensure_columns_is_idempotent(tmp_path):
    init_db(tmp_path / "s.db"); init_db(tmp_path / "s.db")  # no error, nothing added second time

def test_seed_sets_badge_defaults(tmp_path):
    # fresh DB: netflix/disney_plus/apple_tv_plus show_badge True, others False
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_db_migration.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `ensure_columns` (use `PRAGMA table_info`, `sqlalchemy.schema.CreateColumn` for the DDL fragment), model changes, seed badge defaults (`SEED_BADGES = {"netflix", "disney_plus", "apple_tv_plus"}` in `settings_store.py`; for upgraded DBs set them when `"service.show_badge"` is in the returned list).
- [ ] **Step 4: Run** full backend suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat: in-place schema upgrade, Copy table, badge/rules/source columns`

---

### Task 2: Jellyfin client — copies, audio languages, dates, item delete

**Files:**
- Modify: `backend/sweeparr/clients/jellyfin.py`, `backend/sweeparr/domain.py`
- Test: `backend/tests/test_jellyfin.py`, fixture `backend/tests/fixtures/jellyfin_movies_versions.json` (one movie with two MediaSources: 2160p HDR + 1080p, distinct `Id`/`Path`; one movie with Hebrew audio; one with `DateCreated`)

**Interfaces:**
- Produces:
  - `domain.CopyInfo(dataclass)`: `item_id: str, path: str, res: Res, hdr: bool, hebrew_subs: bool, size_bytes: int`.
  - `LocalMedia.audio_langs: list[str] | None = None` (append as last field with default; `local_to_json` writes it, `local_from_json` reads `d.get("audio_langs")`).
  - `JfTitle.copies: list[CopyInfo]` (movies only; one per MediaSource, `item_id = MediaSource["Id"]`), `JfTitle.date_created: datetime | None`.
  - `JellyfinClient.movie_item(jellyfin_id: str) -> JfTitle | None` — fresh fetch of one movie (`/Items?Ids=...`, same Fields).
  - `JellyfinClient.delete_item(item_id: str) -> None` — `DELETE /Items/{item_id}`.
  - `JellyfinClient.can_delete() -> bool | None` — `GET /Users` with the token's user → `Policy.EnableContentDeletion`; None on error.
  - Fields requested for movies add `DateCreated`.

- [ ] **Step 1: Write failing tests** — `test_movie_versions_become_copies` (2 copies, res UHD/HD, hdr True/False, sizes from Size), `test_audio_langs_collected` (`["heb","eng"]` lowercased, all versions), `test_date_created_parsed`, `test_movie_item_fetches_single`, `test_delete_item_calls_delete` (respx/httpx mock asserts `DELETE /Items/abc`), `test_can_delete_reads_policy`, `test_local_json_roundtrip_without_audio_langs` (old JSON without key → `audio_langs is None`).
- [ ] **Step 2: Run** `pytest tests/test_jellyfin.py -v` — FAIL.
- [ ] **Step 3: Implement** in `jellyfin.py`; `_version` also returns path/id; keep `_item_media` semantics unchanged for `LocalMedia`.
- [ ] **Step 4: Run** `pytest tests/test_jellyfin.py tests/test_scan.py -v` — PASS.
- [ ] **Step 5: Commit** `feat(jellyfin): per-version copies, audio languages, item delete`

---

### Task 3: Radarr `movies_info()`

**Files:**
- Modify: `backend/sweeparr/clients/radarr.py`
- Test: `backend/tests/test_arr_clients.py`

**Interfaces:**
- Produces:
  - `RadarrMovie(dataclass)`: `id: int, added: datetime | None, original_language: str | None` (Radarr `originalLanguage.name`, lowercased, e.g. `"hebrew"`), `file_path: str | None` (`movieFile.path`).
  - `RadarrClient.movies_info() -> dict[int, RadarrMovie]` keyed by tmdbId, only `hasFile`.
  - `movies_by_tmdb()` becomes `{k: v.id for k, v in (await self.movies_info()).items()}` (one HTTP call, behaviour unchanged).

- [ ] **Step 1: Failing tests** `test_movies_info_parses_added_language_path` (ISO `added` "2026-10-01T12:00:00Z" → naive UTC datetime), `test_movies_by_tmdb_unchanged`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(radarr): movie added date, original language, file path`

---

### Task 4: Subtitle-age rule (pure)

**Files:**
- Modify: `backend/sweeparr/rules.py`
- Test: `backend/tests/test_rules.py`

**Interfaces:**
- Consumes: `LocalMedia` (Task 2), `RadarrMovie` (Task 3) fields passed as plain values.
- Produces:
  - `SUBTITLE_RULE = "subtitles"`, `STREAMING_RULE = "streaming"`.
  - `evaluate_subtitle_age(*, local: LocalMedia | None, added: datetime | None, now: datetime, days: int, original_language: str | None, bazarr_hebrew: bool | None, bazarr_connected: bool) -> Evaluation`
    - Returns `Verdict.REMOVE` with reason `f"No Hebrew subtitles after {days} days"` and a single `Check("subtitles", VERIFIED, ...)` only when: `local is not None`, `local.local_hebrew_subs is False`, not Hebrew-language, `added` known and `now - added > days`, and (`not bazarr_connected` or `bazarr_hebrew is False`).
    - Otherwise `Verdict.NOT_CANDIDATE` with the keep reason: `"Hebrew-language movie"`, `"Hebrew subtitles present"`, `"Bazarr reports Hebrew subtitles"`, `"Hebrew subtitles unknown"` (local None / `local_hebrew_subs is None` / Bazarr connected but None), `"Added date unknown"`, `f"In library {n} of {days} days"`.
    - Hebrew-language = `original_language in {"hebrew"}` or any of `local.audio_langs` in `{"he","iw","heb"}`. If `original_language is None and local.audio_langs is None` → `"Language unknown"` keep.
  - `combine(streaming: Evaluation, subtitle: Evaluation | None) -> tuple[Evaluation, list[str]]` — result verdict = best of the two by `_VERDICT_RANK` (NOT_CANDIDATE lowest); matched rules = names whose verdict is REMOVE or LIKELY; when both match, reason = `streaming.reason + "; " + subtitle.reason`. `never_suggest` / not-managed KEEP from streaming always wins (subtitle cannot override a KEEP that was caused by `NEVER_SUGGEST` or `NOT_MANAGED`).

- [ ] **Step 1: Failing tests** (parametrised): remove after 31 days; keep at 30 days (`"In library 30 of 30 days"`); Hebrew audio exempt; original language Hebrew exempt; Bazarr says present → keep; Bazarr connected returns None → keep `"Hebrew subtitles unknown"`; Bazarr not connected + Jellyfin no subs → remove; local None → keep; `combine` both match → rules `["streaming","subtitles"]`; `combine` never-suggest wins.
- [ ] **Step 2: Run** `pytest tests/test_rules.py -v` — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(rules): Hebrew-subtitle age rule`

---

### Task 5: Scan wiring — subtitle rule, rules_json, copies

**Files:**
- Modify: `backend/sweeparr/scan.py`, `backend/sweeparr/api/schemas.py`
- Test: `backend/tests/test_scan.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - `GeneralSettings.subtitle_rule_enabled: bool = False`, `GeneralSettings.subtitle_rule_days: int = 30` (validator 1–3650), keys `rules.subtitle_enabled`, `rules.subtitle_days`.
  - `Clients.subtitle_rule: tuple[bool, int]` populated by `deps.build_clients` from general settings.
  - Scan uses `radarr.movies_info()` (replaces `movies_by_tmdb` call); for movies, when enabled, computes `evaluate_subtitle_age` (Bazarr value = the existing per-title `bazarr_subs`, `bazarr_connected = clients.bazarr is not None`), `combine`s, stores `unit.rules_json`. Disabled → `rules_json = ["streaming"]` if streaming REMOVE/LIKELY else `[]`.
  - Copies: for each movie, replace that title's `Copy` rows with `JfTitle.copies`; `tracked = normalise(copy.path) == normalise(radarr.file_path)` where `normalise(p) = p.replace("\\", "/").rstrip("/").casefold()` and comparison is on the **path suffix after the last common directory name** (`movie folder/filename`) to survive Docker path mapping. Preserve `keep_by_user` choice per `jellyfin_item_id` across rescans; otherwise `keep` from `duplicates.suggest_keep` (Task 7 — until then a stub returning the first tracked copy).

- [ ] **Step 1: Failing tests** — `test_subtitle_rule_marks_old_movie_remove` (fake clients, rule enabled, 40 days old, no subs → verdict remove, rules_json `["subtitles"]`), `test_subtitle_rule_disabled_by_default`, `test_both_rules_recorded`, `test_copies_written_and_tracked_by_path_suffix` (Radarr path `/movies/Dune (2021)/Dune.2160p.mkv`, Jellyfin `D:\media\movies\Dune (2021)\Dune.2160p.mkv` → tracked), `test_keep_by_user_survives_rescan`.
- [ ] **Step 2: Run** `pytest tests/test_scan.py -v` — FAIL. **Step 3: Implement.** **Step 4: Run** full suite — PASS.
- [ ] **Step 5: Commit** `feat(scan): subtitle rule, matched rules, movie copies`

---

### Task 6: Deleter — rule-aware re-check

**Files:**
- Modify: `backend/sweeparr/deleter.py`
- Test: `backend/tests/test_deleter.py`

**Interfaces:**
- Consumes: `Unit.rules_json`, `JellyfinClient.movie_item`, `RadarrClient.movies_info`, `evaluate_subtitle_age`, `combine`.
- Produces: `_Batch.recheck_subtitles(t: Title) -> Evaluation | str` (fresh Jellyfin item + fresh Radarr info + fresh Bazarr; any exception → `"could not re-check: ..."`). `delete_unit` re-check: a unit passes if **any** rule in `rules_json` still yields REMOVE on fresh data (streaming via existing path; subtitles via `recheck_subtitles`). `rules_json is None` (v1 rows) → treated as `["streaming"]`. History `service_name` = streaming service when streaming passed, else `"No Hebrew subtitles"`.

- [ ] **Step 1: Failing tests** — `test_subtitle_only_unit_deletes_after_fresh_recheck`, `test_subtitle_unit_skipped_when_subs_appeared` (fresh Jellyfin shows Hebrew → skipped `"re-check: Hebrew subtitles present"`), `test_v1_unit_without_rules_json_uses_streaming`, `test_subtitle_recheck_error_skips_not_aborts`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** `pytest tests/test_deleter.py -v` — PASS.
- [ ] **Step 5: Commit** `feat(deleter): re-check by matched rule`

---

### Task 7: Duplicates — logic, API, delete

**Files:**
- Create: `backend/sweeparr/duplicates.py`, `backend/sweeparr/api/duplicates.py`
- Modify: `backend/sweeparr/deleter.py`, `backend/sweeparr/scan.py` (replace stub), `backend/sweeparr/main.py`
- Test: `backend/tests/test_duplicates.py`

**Interfaces:**
- Produces:
  - `duplicates.keep_rank(c: Copy) -> tuple` = `(c.res, c.hdr, c.hebrew_subs, c.size_bytes)`.
  - `duplicates.suggest_keep(copies: list[Copy]) -> Copy` = max by `keep_rank`; ties → tracked copy.
  - `duplicates.group_status(copies: list[Copy]) -> Literal["ok","import_first","no_tracked"]` — `no_tracked` if no copy is tracked; `import_first` if the kept copy is not tracked; else `ok`.
  - `duplicates.deletable(copy: Copy, group: list[Copy]) -> str | None` — None if deletable, else reason: `"kept copy"`, `"managed by Radarr"`, `"import the kept copy in Radarr first"`, `"Radarr's copy unknown"`.
  - API (protected):
    - `GET /duplicates` → `[{titleId, title, year, posterUrl, status, reclaimableBytes, copies:[{copyId, path, res, hdr, hebrewSubs, sizeBytes, tracked, keep, deletable, reason}]}]`, only groups with ≥2 copies, sorted by reclaimable desc.
    - `POST /duplicates/{title_id}/keep` body `{copyId}` → sets `keep`/`keep_by_user`; 404 unknown.
    - `POST /duplicates/delete` body `{copyIds: number[]}` → `DeleteOutcome[]` (reuse shape; `unitId` null, `titleId` set).
  - `deleter.delete_copies(session_factory, clients, copy_ids: list[int]) -> list[DeleteOutcome]` — under `scan._scan_lock`; per copy: re-fetch `jellyfin.movie_item(title.jellyfin_id)` and `radarr.movies_info()`; recompute tracked/kept on fresh data; refuse if `deletable()` returns a reason or the kept copy is missing from the fresh item (`"kept copy no longer present"`); if `jellyfin.can_delete()` is False → skipped `"enable deletion for the Sweeparr user in Jellyfin"`; else `delete_item`, delete `Copy` row, History row (`kind="duplicate_delete"`, `service_name=None`, actions `["Jellyfin: deleted <basename>"]`); finally one Jellyfin refresh.

- [ ] **Step 1: Failing tests** — `test_suggest_keep_order` (UHD SDR beats HD HDR; HDR beats SDR at same res; Hebrew subs tiebreak; size last), `test_group_status_import_first`, `test_api_lists_only_groups`, `test_keep_switch_persists`, `test_delete_refuses_kept_and_tracked` (crafted request with tracked copy id → skipped `"managed by Radarr"`), `test_delete_refuses_when_kept_vanished`, `test_delete_untracked_calls_jellyfin_and_writes_history`, `test_delete_without_jellyfin_rights_skips`, `test_no_tracked_copy_nothing_deletable` (Review Focus 2).
- [ ] **Step 2: Run** `pytest tests/test_duplicates.py -v` — FAIL. **Step 3: Implement.** **Step 4: Run** full suite — PASS.
- [ ] **Step 5: Commit** `feat: duplicates finder with Jellyfin delete of untracked copies`

---

### Task 8: Streaming badges (backend)

**Files:**
- Modify: `backend/sweeparr/api/settings.py`, `backend/sweeparr/api/candidates.py`, `backend/sweeparr/api/library.py`, `backend/sweeparr/settings_store.py`, `backend/sweeparr/domain.py` (`ServiceSettings.show_badge: bool = False`)
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Produces:
  - `ServiceView.show_badge` (camel `showBadge`) on GET/PUT `/settings/services`.
  - `unit_view(...)["badges"]: list[{service, presentation, url}]` — from `unit.offers_json`, `monetization == "FLATRATE"`, service `show_badge` True, one per service (best presentation), ordered by service name. `presentation` is `"SD"|"HD"|"UHD"|None`.
  - Duplicate groups (Task 7 API) also carry `badges` computed from the title's first unit.

- [ ] **Step 1: Failing tests** — `test_badges_only_for_shown_services` (offer on netflix shown, prime hidden), `test_badges_ignore_subscription` (netflix unsubscribed still badged), `test_services_put_show_badge`.
- [ ] **Step 2–4:** run FAIL → implement → run PASS.
- [ ] **Step 5: Commit** `feat: informational streaming badges`

---

### Task 9: Tools framework (adapter protocol, storage, guard, API)

**Files:**
- Create: `backend/sweeparr/tools/__init__.py`, `backend/sweeparr/tools/base.py`, `backend/sweeparr/api/tools.py`
- Modify: `backend/sweeparr/main.py`
- Test: `backend/tests/test_tools_base.py`, `backend/tests/test_tools_api.py`

**Interfaces:**
- Produces (in `tools/base.py`):
  - `ToolConfig(dataclass)`: `url: str | None, api_key: str | None, username: str | None, password: str | None, enabled: bool = False`. Stored under settings key `f"tool.{tool_id}"`; `load_tool_config(store, tool_id)`, `save_tool_config(store, tool_id, cfg)`.
  - `ToolStatus(dataclass)`: `reachable: bool, version: str | None, supported: bool, writable: bool, dry_run: bool | None, running: bool | None, last_run: str | None, next_run: str | None, last_result: str | None, jobs: list[ToolJob], error: str | None`.
  - `ToolJob(dataclass)`: `id: str, name: str, enabled: bool | None, can_toggle: bool, can_run: bool`.
  - `ToolSummary(dataclass)`: `stats: list[ToolStat]`, `ToolStat(label: str, value: float | int | str, format: Literal["number","bytes","text"])`.
  - `SettingsResult(dataclass)`: `values: dict, writable: bool, reason: str | None` (reason e.g. `"Cleanuparr 3.x is not supported by this Sweeparr — edit in Cleanuparr"`, `"Cleanuparr settings changed shape (field 'x' added) — edit in Cleanuparr"`).
  - `SaveResult(dataclass)`: `values: dict, mismatches: list[str]` (fields whose re-read value ≠ sent value).
  - `class ToolAdapter(Protocol)`: attributes `tool_id: str`, `name: str`, `supported_major: int`, `settings_shape: dict` (recorded shape), `destructive_fields: dict[str, str]` (dotted field path → confirm text); async methods `test() -> str`, `status() -> ToolStatus`, `summary(hours: int) -> ToolSummary`, `run(job_id: str | None) -> str`, `set_job_enabled(job_id: str, on: bool) -> None`, `get_settings() -> SettingsResult`, `put_settings(changes: dict) -> SaveResult`.
  - `shape_of(value) -> dict | str` — recursive: dict → `{key: shape_of(v)}`, list → `[shape_of(first)]` or `"list"` when empty, scalars → `"str"|"int"|"float"|"bool"|"null"`.
  - `shape_diff(recorded, live) -> list[str]` — dotted paths added/removed/retyped (`"null"` matches any scalar).
  - `guard(adapter, version: str | None, live_settings: dict) -> tuple[bool, str | None]` — major from `version.split(".")[0]`; unknown version → not writable.
  - `diff_changes(before: dict, after: dict) -> dict` — nested changed fields only.
  - `needs_confirm(adapter, changes: dict) -> list[str]` — confirm texts for any changed path in `destructive_fields` (only when the new value is the destructive one, encoded per field as `"path=value"` keys, e.g. `"general.dryRun=false"`).
- `tools/__init__.py`: `TOOLS: dict[str, type[ToolAdapter]]` (filled by Tasks 10–11); `make_tool(tool_id, http, cfg) -> ToolAdapter | None` (None if not enabled or url missing).
- API (protected), `api/tools.py`:
  - `GET /tools` → `[{id, name, enabled, configured}]`.
  - `GET /tools/{id}/config` / `PUT /tools/{id}/config` (masked secrets, MASK preserves stored value like v1) / `POST /tools/{id}/test`.
  - `GET /tools/{id}/status`, `POST /tools/{id}/run` body `{jobId?}`, `POST /tools/{id}/jobs/{jobId}` body `{enabled}`.
  - `GET /tools/{id}/settings` → `SettingsResult`; `PUT /tools/{id}/settings` body `{changes, confirmed: string[]}` → 409 `{needsConfirm: [...]}` if `needs_confirm` has texts not in `confirmed`; 409 `{readOnly: reason}` if guard fails; else `SaveResult`.
  - Every successful run/toggle/settings save writes History (`source=tool_id`, `kind` per action, `title_name` = tool name, actions = human text, e.g. `"Run now: queue_cleaner"`, `"Settings: general.dryRun false → true"`).
  - Unknown id → 404; disabled tool → 409 `"Tool is not enabled"`; adapter `UpstreamError` → 502 with message.

- [ ] **Step 1: Failing tests** with a `FakeTool` registered in `TOOLS` via monkeypatch: `test_shape_diff_detects_added_removed_retyped`, `test_guard_major_mismatch_read_only`, `test_guard_unknown_version_read_only`, `test_diff_changes_nested_only_changed`, `test_needs_confirm_only_on_destructive_value`, `test_config_secrets_masked_and_preserved`, `test_disabled_tool_409`, `test_settings_put_requires_confirm`, `test_settings_put_read_only_409`, `test_run_writes_history_with_source`, `test_status_upstream_error_502` (Review Focus 3).
- [ ] **Step 2: Run** `pytest tests/test_tools_base.py tests/test_tools_api.py -v` — FAIL. **Step 3: Implement.** **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(tools): adapter protocol, version/shape guard, tool API`

---

### Task 10: Cleanuparr adapter

**Files:**
- Create: `docs/superpowers/notes/cleanuparr-api.md`, `backend/sweeparr/tools/cleanuparr.py`, `backend/tests/fixtures/cleanuparr/*.json`
- Modify: `backend/sweeparr/tools/__init__.py`
- Test: `backend/tests/test_tool_cleanuparr.py`

**Interfaces:**
- Consumes: Task 9 protocol.
- Produces: `CleanuparrTool` (`tool_id="cleanuparr"`, `name="Cleanuparr"`), registered in `TOOLS`.

- [ ] **Step 1: Research (checkable: notes file exists with every row filled).** Download the latest stable Cleanuparr release source (GitHub `Cleanuparr/Cleanuparr`, tag noted) into a fresh scratch dir; from its controllers record in `docs/superpowers/notes/cleanuparr-api.md`: release tag + major; auth scheme for each route (API key header accepted? else login route + token format); routes for version/status, `/api/stats`, each job (list, trigger, enable/disable), each settings section (GET/PUT path + JSON shape); which fields are destructive (dry run, delete options). Mark everything taken from source, not a live instance.
- [ ] **Step 2: Write fixtures** from the notes (hand-written, file header comment `"source": "<tag> source, hand-written"` key) for status, stats, jobs, each settings section; set `settings_shape = shape_of(<merged settings fixture>)`, `supported_major` from tag.
- [ ] **Step 3: Failing tests** (httpx `MockTransport` serving fixtures): `test_status_parses_version_dry_run_jobs`, `test_summary_from_stats` (stats include removed downloads count, strikes, freed bytes if present → `ToolStat`s), `test_run_job_calls_trigger_route`, `test_toggle_job`, `test_get_settings_merges_sections`, `test_put_settings_sends_only_changed_section`, `test_login_used_when_api_key_rejected` (only if notes say login is needed; otherwise `test_api_key_header_sent`), `test_html_login_page_is_unreachable_error` (200 with `text/html` → `UpstreamError`).
- [ ] **Step 4: Run** — FAIL. **Step 5: Implement** `CleanuparrTool` per notes; `destructive_fields` includes the dry-run field set to false and any delete-content toggles set to true.
- [ ] **Step 6: Run** `pytest tests/test_tool_cleanuparr.py -v` — PASS.
- [ ] **Step 7: Commit** `feat(tools): Cleanuparr adapter`

---

### Task 11: qbit_manage adapter

**Files:**
- Create: `docs/superpowers/notes/qbit-manage-api.md`, `backend/sweeparr/tools/qbit_manage.py`, `backend/tests/fixtures/qbit_manage/*.json`
- Modify: `backend/sweeparr/tools/__init__.py`, (`backend/pyproject.toml` only if YAML parsing needed)
- Test: `backend/tests/test_tool_qbit_manage.py`

**Interfaces:**
- Produces: `QbitManageTool` (`tool_id="qbit_manage"`, `name="qbit_manage"`), registered.

- [ ] **Step 1: Research (checkable: notes file filled).** Latest stable `StuffAnThings/qbit_manage` source: web API routes (version, status/last run, `/api/run-command` body schema and command flags, config list/read/write and whether it exchanges JSON or raw YAML, schedule get/set), auth header (`X-API-Key`), which config keys are destructive (`share_limits.*.cleanup` with destructive `share_limit_action`, `recyclebin.enabled=false`, `orphaned.empty_after_x_days=0`).
- [ ] **Step 2: Fixtures** (hand-written from source, marked) + `settings_shape`, `supported_major`.
- [ ] **Step 3: Failing tests** — `test_status_version_and_schedule`, `test_run_command_sends_flags` (`run(job_id="rem_orphaned")` → body includes that command), `test_jobs_are_commands_not_toggleable` (unless API supports schedule pause → then `test_pause_schedule`), `test_get_settings_from_config`, `test_put_settings_preserves_unrendered_sections` (sections absent from the page round-trip unchanged), `test_destructive_share_limit_requires_confirm`.
- [ ] **Step 4: Run** — FAIL. **Step 5: Implement.** If config is raw YAML: parse with `ruamel.yaml` round-trip loader, apply changes in place, dump; comments loss is accepted per spec but unrendered keys must survive. **Step 6: Run** — PASS.
- [ ] **Step 7: Commit** `feat(tools): qbit_manage adapter`

---

### Task 12: Dashboard API, refresh job, history source filter, widget

**Files:**
- Create: `backend/sweeparr/api/dashboard.py`
- Modify: `backend/sweeparr/scheduler.py`, `backend/sweeparr/api/history.py`, `backend/sweeparr/api/widget.py`, `backend/sweeparr/api/system.py`, `backend/sweeparr/main.py`
- Test: `backend/tests/test_dashboard.py`, `backend/tests/test_scheduler.py`, `backend/tests/test_api.py`

**Interfaces:**
- Produces:
  - `refresh_tools(app) -> None` — for each enabled tool: `status()` + `summary(168)`; each tool isolated (exception → stored `{"error": msg}`); stores `tool_status.<id>` = `{"at": iso, "status": asdict, "summary": asdict}` in settings. Scheduler job id `tools`, `IntervalTrigger(minutes=5)`, `coalesce=True`, `max_instances=1`. Listed in `/system/tasks` as `"Refresh tools"` with `POST /system/tasks/tools`.
  - `GET /dashboard` → `{totals: {reclaimableBytes, likelyBytes, duplicatesBytes, freed30dBytes}, sweeparr: {removeCount, removeBytes, likelyCount, likelyBytes, duplicateGroups, duplicatesBytes, lastScan, lastResult}, tools: [{id, name, at, status, summary, error}], items: [...]}`; `items` = combined list: unit rows with verdict remove/likely (unit_view + `sources: ["streaming"|"subtitles"...]`) plus duplicate groups (`sources: ["duplicates"]`), deduplicated by `titleId` (a title in both → one row, sources merged, `sizeBytes` = max of unit size and duplicate reclaimable, never summed). Totals: `reclaimableBytes` = sum REMOVE unit sizes; `duplicatesBytes` = sum of deletable duplicate copy sizes for titles **not** already counted in REMOVE; `freed30dBytes` per Global Constraints.
  - `POST /dashboard/refresh` → runs `refresh_tools` now, returns `GET /dashboard` body.
  - `GET /history?source=<id>` filter (`sweeparr` or tool id); response items gain `source`, `kind`.
  - `/widget` adds `duplicatesBytes`, `freed30dBytes`; existing fields unchanged.

- [ ] **Step 1: Failing tests** — `test_dashboard_totals_no_double_count` (title REMOVE 10 GB + duplicate extra 4 GB → reclaimable 10, duplicatesBytes 0, one item with sources `["streaming","duplicates"]`), `test_dashboard_tool_error_isolated` (one tool raising, other OK → both present, one with `error`), `test_refresh_job_registered_every_5_min`, `test_history_source_filter`, `test_freed_30d_excludes_older_and_tool_rows`, `test_widget_backward_compatible`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** full suite — PASS.
- [ ] **Step 5: Commit** `feat: dashboard API and tool refresh job`

---

### Task 13: Frontend — Dashboard page and navigation

**Files:**
- Create: `frontend/src/pages/Dashboard.tsx`, `frontend/src/pages/Dashboard.test.tsx`, `frontend/src/dashboard/ToolCard.tsx`, `frontend/src/dashboard/Dashboard.module.css`, `frontend/src/dashboard/types.ts`, `frontend/src/components/StreamBadges.tsx`, `frontend/src/components/StreamBadges.test.tsx`
- Modify: `frontend/src/layout/nav.ts`, `frontend/src/App.tsx`, `frontend/src/candidates/types.ts` (`badges`, `sources`)

**Interfaces:**
- Consumes: `GET /dashboard`, `POST /dashboard/refresh`, `POST /tools/{id}/run`, `POST /tools/{id}/jobs/{jobId}`, `POST /system/tasks/scan`.
- Produces: route `/dashboard`; `/` and `*` redirect to `/dashboard`; nav item `{label:"Dashboard", icon: faGauge, to:"/dashboard"}` first; Settings children gain `Tools` group entries per enabled tool (`/settings/tools/cleanuparr`, `/settings/tools/qbit_manage`) — nav reads `GET /tools`.
  - History page: "Source" select (All, Sweeparr, each tool) → `?source=`; rows show source and kind.
  - `<StreamBadges badges={Badge[]} />` — service name chip + presentation; link when `url`.
  - `<ToolCard tool={DashboardTool} />` — name, status dot (green reachable / red error / grey disabled), version, `DRY RUN` badge when `dryRun`, "read-only" badge when `!writable`, stats (bytes via `format.ts`), last/next run, buttons: Run now (per job menu when >1 runnable job), pause/resume per toggleable job, ⚙ link to settings page.

- [ ] **Step 1: Failing tests** — `renders totals and tool cards`, `tool error card shows message and other cards render`, `run now posts to tool and toasts result`, `combined list shows one row per title with source badges`, `badges render presentation and link`, `root redirects to dashboard`, `history source filter adds ?source=` (in `pages/History.test.tsx`).
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/pages/Dashboard.test.tsx src/components/StreamBadges.test.tsx` — FAIL.
- [ ] **Step 3: Implement** using v1 page structure (`candStyles.page`, `PageToolbar` with Refresh), cards grid `repeat(auto-fill, minmax(280px, 1fr))`, stacked on mobile.
- [ ] **Step 4: Run** `npm test` — PASS; `npm run build` — PASS.
- [ ] **Step 5: Commit** `feat(ui): dashboard page`

---

### Task 14: Frontend — Connect tool cards, Subscriptions badges, Rules subtitle setting

**Files:**
- Modify: `frontend/src/pages/settings/Connect.tsx`, `Subscriptions.tsx`, `Rules.tsx`, `General.tsx`, `generalSettings.ts` + their tests

**Interfaces:**
- Consumes: `/tools`, `/tools/{id}/config`, `/tools/{id}/test`, `/settings/services` (`showBadge`), `/settings/general` (`subtitleRuleEnabled`, `subtitleRuleDays`).
- Produces: Connect gets a "Cleanup tools" section: per tool card URL, API key, (Cleanuparr: username/password fields shown only when `/tools/cleanuparr/config` returns `needsLogin: true`), "Enabled in Sweeparr" switch, Test. Settings → General gets a "Media path mappings" fieldset (rows of Jellyfin path prefix → path inside Sweeparr, add/remove, Test button calling `POST /settings/general/media-paths/test` showing ok/message per row) — owner decision 2026-12-01, see Task 7b brief. Subscriptions table adds "Show badge" checkbox column. Rules adds fieldset "No Hebrew subtitles" with enable checkbox, days input (1–3650, error `"Days must be between 1 and 3650"`), help text `"Bazarr has had X days to find subtitles. Hebrew-language movies are skipped."` with X = current value.

- [ ] **Step 1: Failing tests** — `tool card saves config and toggles enabled`, `cleanuparr login fields only when needed`, `show badge column saves`, `subtitle rule fields validate and save`, `media path mappings add, test and save`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** `npm test` — PASS.
- [ ] **Step 5: Commit** `feat(ui): tool connections, badge and subtitle-rule settings`

---

### Task 15: Frontend — duplicates view and badges on Candidates/Library

**Files:**
- Create: `frontend/src/candidates/Duplicates.tsx`, `frontend/src/candidates/Duplicates.test.tsx`
- Modify: `frontend/src/pages/Candidates.tsx`, `frontend/src/pages/Library.tsx`, `frontend/src/candidates/views.tsx`, `frontend/src/candidates/UnitDetails.tsx`

**Interfaces:**
- Consumes: `/duplicates`, `/duplicates/{titleId}/keep`, `/duplicates/delete`, `badges`/`sources` on unit rows.
- Produces: Candidates toolbar filter "Duplicates" (switches to `<Duplicates/>`); each group row: poster, title, status text (`import_first` → `"Better copy isn't managed by Radarr — import it in Radarr (Manual Import), then rescan"`; `no_tracked` → `"Can't tell which copy Radarr manages — nothing can be deleted"`), copies table (quality, path, Radarr/extra, size, "Keep this one" radio, select checkbox only when `deletable`), selection bar "N copies · X GB · Delete" → `ConfirmDialog` listing basenames + "Files are deleted from disk by Sweeparr. This cannot be undone." Unit rows show `<StreamBadges>` and reason text including subtitle reason.

- [ ] **Step 1: Failing tests** — `lists groups with status text`, `keep switch posts and refetches`, `only deletable copies selectable`, `delete confirms and reports outcomes`, `candidate row shows badges and subtitle reason`.
- [ ] **Step 2–4:** FAIL → implement → `npm test` PASS.
- [ ] **Step 5: Commit** `feat(ui): duplicates and streaming badges`

---

### Task 16: Frontend — native tool settings pages

**Files:**
- Create: `frontend/src/pages/settings/tools/ToolSettingsShell.tsx`, `CleanuparrSettings.tsx`, `QbitManageSettings.tsx`, tests for each
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- Consumes: `GET/PUT /tools/{id}/settings` (409 `needsConfirm` / `readOnly`), Task 10/11 notes for field lists.
- Produces:
  - `<ToolSettingsShell toolId name render>` — loads settings, header (version, "Supported: N.x", "Open in <tool>" link to tool URL), read-only banner with `reason` (all inputs `disabled`), `SaveToolbar` + `useDraft`, on save sends `diff` of draft vs server; on 409 `needsConfirm` opens `ConfirmDialog` listing each text, resends with `confirmed`; after save shows mismatches list `"<field>: tool stored <value>"` if any; unsaved-changes guard on navigation (`useBlocker`).
  - Cleanuparr page: one fieldset per settings section from notes (labels + help text under each field).
  - qbit_manage page: fieldsets per config section from notes; command run dialog listing commands; one-time warning dialog before first save: `"Saving from Sweeparr removes comments from qbit_manage's config.yml."` (remembered in settings key `tools.qbit_manage.yaml_warning_ack` via `PUT /tools/qbit_manage/config`'s `ackYamlWarning`).
  - Routes `/settings/tools/cleanuparr`, `/settings/tools/qbit_manage`.

- [ ] **Step 1: Failing tests** — `read-only banner disables inputs`, `destructive change asks confirm then saves`, `mismatch shown after save`, `qbit yaml warning shown once`, `sends only changed fields`.
- [ ] **Step 2–4:** FAIL → implement → `npm test` and `npm run build` PASS.
- [ ] **Step 5: Commit** `feat(ui): native Cleanuparr and qbit_manage settings`

---

### Task 17: Docs and first-run checklist

**Files:**
- Modify: `README.md`, `docker-compose.example.yml`

- [ ] **Step 1:** README: Dashboard section; "Cleanup tools" configuration (enable qbit_manage web API with `QBT_WEB_SERVER=true`; Cleanuparr API key location; tools off by default); subtitle rule and duplicates explanation (Jellyfin user needs "Allow media deletion"); caveat that tool adapters were built from source of the noted release tags and go read-only on other majors or changed settings shape; widget new fields.
- [ ] **Step 2:** First-run checklist items: connect Cleanuparr/qbit_manage, verify status/stats/run/toggle/settings round-trip against real instances and update fixtures from real responses; duplicate delete on a test movie with two versions; subtitle rule on a movie older than X days.
- [ ] **Step 3:** compose example: commented `cleanuparr` and `qbit_manage` services on the same network.
- [ ] **Step 4: Run** full backend + frontend tests and `npm run build` — PASS.
- [ ] **Step 5: Commit** `docs: hub setup, tools, subtitle rule, duplicates`
