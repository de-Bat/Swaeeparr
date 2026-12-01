# qbit_manage API notes (for the Sweeparr adapter)

**Source:** GitHub `StuffAnThings/qbit_manage`, release tag **v5.0.0** (latest stable, published 2026-11-29),
commit `c38da4500cb1315d53d5440c5eded55d2150b56b`. **Major: 5** (`supported_major = 5`).

Everything below was read from that release's source code, **not** from a live instance (none
available). Paths are relative to the repo root. Verify against a real instance on first run.

## Server and serialization

- FastAPI app in `modules/web_api.py` (`WebAPI`), started with `--web-server` / `QBT_WEB_SERVER=true`,
  port **8181** by default (`docs/Web-API.md`). Optional base URL (`QBT_BASE_URL`): every route is then
  under `<base>/api/...`; Sweeparr's configured URL must include that base path.
- JSON in and out (FastAPI / pydantic). Errors are `{"detail": "..."}` with 4xx/5xx; auth failures are
  **plain text** 401/415/429 (`modules/auth.py`, `AuthenticationMiddleware.dispatch`).
- Unknown non-API paths serve the SPA `index.html` (200 `text/html`, `catch_all` in `modules/web_api.py`);
  unknown `/api/...` paths are 404. The adapter treats any non-JSON answer as an error (`ToolClient`).

## Auth

- Header **`X-API-Key`** (case-insensitive; `modules/auth.py` `AuthenticationMiddleware._identify`
  reads `request.headers.get("x-api-key")`, compared with `authentication.api_key` in
  `qbm_settings.yml` via `api_key_ok`). HTTP Basic also works; Sweeparr uses the key (`needs_login = False`).
- Requests with `X-API-Key` skip the same-origin / JSON content-type write checks
  (`dispatch`: `UNSAFE_METHODS and not (_is_api(path) and "x-api-key" in request.headers)`).
- 10 failed key attempts per minute per address → 429 (`is_rate_limited`).
- The API key is created in qbit_manage's Web UI (Settings → Security); an API key **cannot** change
  `/api/security` (`docs/Web-API.md`). Sweeparr never reads or writes the security routes.

## Routes used

All registered in `modules/web_api.py` `WebAPI.__post_init__` (`api_router.*`), prefix `/api`.

| Purpose | Route | Answer | Source |
|---|---|---|---|
| Version | `GET /api/version` | `{version: "5.0.0", branch, build, latest_version, update_available}`; `"Unknown"` on failure | `WebAPI.get_version`, `modules/util.py` `get_current_version` |
| Scheduler | `GET /api/scheduler` | `{current_schedule: {type: "cron"/"interval", value} or null, next_run: ISO or null, next_run_str, is_running: bool, source, persistent, file_exists, disabled}` | `WebAPI.get_scheduler_status` |
| Last run | `GET /api/health_details` | `{status, timestamp, version, branch, application: {web_api_responsive, can_accept_requests, queue_size, has_queued_requests, next_scheduled_run, next_scheduled_run_text, scheduler_alive, last_run: ISO or null, last_run_result: "success"/"failed"/null}, directories: {...}, issues: [str]}` | `WebAPI.health_details` / `health_check`; `last_run`/`last_run_result` set in `qbit_manage.py` `start()` (`finally:` block) — scheduled runs only |
| Config list | `GET /api/configs` | `{configs: ["config.yml", ...], default_config: "config.yml"}`; settings/secret files are filtered out | `WebAPI.list_configs` |
| Config read | `GET /api/configs/{filename}` | `{filename, data: {...parsed YAML...}, last_modified, size}`. `!ENV VAR` references come back as the string `"!ENV VAR"`; secret values come back as **`"<redacted>"`** | `WebAPI.get_config`, `redact_secrets`, `SECRET_KEYS` |
| Config write | `PUT /api/configs/{filename}` | body `{data: {...whole config...}, restored_from?: str}` → `{status: "success", message, backup_file}` | `WebAPI.update_config`, `ConfigRequest` |
| Run commands | `POST /api/run-command` | see below | `WebAPI.run_command`, `_execute_command`, `CommandRequest` |

**Config exchange is JSON, not raw YAML.** qbit_manage parses and writes the YAML itself
(`_write_yaml_config` → `YAML.save_preserving_format` in `modules/util.py`), so Sweeparr needs no
YAML library (`ruamel.yaml` **not** added). The PUT **replaces the whole file** with `data`, so the
adapter GETs the whole config, edits the rendered keys in place and PUTs everything back; sections it
does not render go back exactly as read.

**Redacted secrets round-trip.** `update_config` calls `restore_redacted(request.data, stored, ...)`:
every `"<redacted>"` sent back unchanged is replaced with the stored value. Refused (400) only when a
host/URL next to a redacted secret changed, or a list holding one changed length; an API-key caller
may not add or change `!ENV` references (403, `_env_refs_allowed`). The adapter never touches those
sections, so they restore cleanly. Secrets: keys `pass, password, password_hash, apikey, api_key,
token, secret, client_secret, notify_url`, and any `http(s)://` value under `webhooks`.

### POST /api/run-command

Body (`CommandRequest`): `config_file` str (default `"config.yml"`, a name inside the config dir),
`commands` [str] (required), `hashes` [str], `dry_run` bool (**default false**), `skip_cleanup` bool,
`skip_qb_version_check` bool, `log_level` str or null.

- Valid commands (`_execute_command`, `command_flags`): `recheck`, `cat_update`, `tag_update`,
  `rem_unregistered`, `tag_tracker_error`, `rem_orphaned`, `tag_nohardlinks`, `share_limits`
  (`skip_cleanup`, `skip_qb_version_check` are also accepted there but are flags, not jobs). Anything
  else → 400 `Invalid command: <x>`.
- A web-API run **ignores the config's `commands:` section**, including `dry_run`
  (`modules/config.py` `process_config_commands`: `_from_web_api` → `self.commands = self.args`), and
  `dry_run`, `skip_cleanup` and `skip_qb_version_check` default to **false** (`_execute_command`).
  With `skip_cleanup` false, every run empties old recycle-bin / orphaned files (`config.py`
  `cleanup_dirs`). The adapter therefore always sends all three from the config's `commands` section;
  missing `dry_run` / `skip_cleanup` → `true` (missing = keep), missing `skip_qb_version_check` → `false`.
- **Synchronous:** the response arrives when the run has finished:
  `{status: "success", message, results: [{config_file, stats}]}`. If a run is already in progress:
  `{status: "queued", message, config_file, commands}`. The adapter sends it **once** (no retry — a
  retried POST would queue a second run) and treats a read timeout as "started, still running".

### Schedule (not used by the adapter)

- `PUT /api/schedule` body `{schedule: "<cron>" or "<minutes>", type?: "cron"/"interval"}` saves
  `qbm_settings.yml` `schedule:` (`WebAPI.update_schedule`).
- `POST /api/schedule/persistence/toggle` flips `schedule.disabled` (`Scheduler.toggle_persistence`
  in `modules/scheduler.py`). This is **not a pause**: with the file schedule disabled, qbit_manage
  falls back to the `QBT_SCHEDULE` env schedule. There is no pause/resume route, so commands are
  **not toggleable jobs** in Sweeparr; whether a scheduled run includes a command is the config's
  `commands.<name>` value (Settings page).

## Config sections

Keys and defaults from `modules/config.py` (`process_config_commands`, `process_config_settings`
(~line 399), `process_config_share_limits` (~line 700–1040), `process_config_recyclebin` (~1094),
`process_config_directories` (~1201)); sample `config/config.yml.sample`. `check_for_attribute`
(`modules/util.py`) writes missing defaults into the file on a run (`save=True`), so a config that
has run once has every key.

| Section | Rendered by Sweeparr | Keys (type, default) |
|---|---|---|
| `commands` | yes | `dry_run`, `recheck`, `cat_update`, `tag_update`, `rem_unregistered`, `tag_tracker_error`, `rem_orphaned`, `tag_nohardlinks`, `share_limits`, `skip_qb_version_check`, `skip_cleanup` (all bool, false). **If the section is present it overrides the env commands for scheduled runs**; if absent, env vars decide — the adapter then refuses to write it (creating it would silently switch off the env commands). |
| `settings` | yes | `force_auto_tmm` bool, `tracker_error_tag` str `issue`, `nohardlinks_tag` str `noHL`, `stalled_tag` str `stalledDL`, `private_tag` str/null, `share_limits_tag` str `~share_limit`, `share_limits_min_seeding_time_tag`, `share_limits_min_num_seeds_tag`, `share_limits_last_active_tag` str, `cat_filter_completed` bool, `share_limits_filter_completed` bool, `tag_nohardlinks_filter_completed` bool, `rem_unregistered_filter_completed` bool, `cat_update_all` bool, `force_auto_tmm_ignore_tags` [str], `disable_qbt_default_share_limits` bool, `tag_stalled_torrents` bool, `rem_unregistered_ignore_list` [str], `rem_unregistered_grace_minutes` int 10, `rem_unregistered_max_torrents` int 10 |
| `share_limits` | yes (existing groups only) | map of **user-named groups** → `priority` int/float, `include_all_tags`, `include_any_tags`, `exclude_all_tags`, `exclude_any_tags`, `categories` [str], `min_torrent_size`, `max_torrent_size` str (`"40GB"`), `max_ratio` float -1, `max_seeding_time`, `max_last_active` (time: `"90d"` or minutes int) -1, `min_seeding_time`, `min_last_active` time 0, `limit_upload_speed` int -1, `upload_speed_on_limit_reached` int 0, `enable_group_upload_speed`, `group_upload_speed_exclude_stopped` bool false, `reset_upload_speed_on_unmet_minimums` bool true, **`cleanup` bool false**, `resume_torrent_after_change` bool true, `add_group_to_tag` bool true, `min_num_seeds` int 0, `custom_tag` str/null, **`share_limit_action`** str `Default` (`Default`/`Stop`/`Remove`/`RemoveWithContent`/`EnableSuperSeeding`, `SHARE_LIMIT_ACTIONS`). `cleanup: true` with `Remove`/`RemoveWithContent` is rejected by qbit_manage at startup (`validate_share_limit_action`); the adapter refuses to save it. |
| `recyclebin` | yes | **`enabled`** bool true, **`empty_after_x_days`** int/null, `save_torrents` bool, `split_by_category` bool |
| `orphaned` | yes | **`empty_after_x_days`** int/null, `min_file_age_minutes` int 0, `exclude_patterns` [str], **`max_orphaned_files_to_delete`** int 50 (-1 = no safeguard) |
| `qbt` | **no** (qBittorrent host and credentials) | `host`, `user`, `pass`, `apikey` |
| `directory`, `cat`, `cat_change`, `tracker`, `nohardlinks`, `apprise`, `notifiarr`, `webhooks` | no | free-form maps keyed by user names (categories, trackers, paths) and notification secrets; round-tripped unchanged |

Missing keys of rendered sections are shown as `null` (lists as `[]`); a single string where a list
is expected is shown as a one-item list. Keys the adapter does not know are kept in the values, so
the shape guard turns the page read-only instead of hiding them. Group names containing `.` make the
page read-only (dotted settings paths can't address them).

## Destructive settings (confirm required)

| Change | Effect | Source |
|---|---|---|
| `commands.dry_run=false` | scheduled runs really act | `config.yml.sample` |
| `commands.rem_unregistered=true` | removes unregistered torrents (and their files unless cross-seeded) | `modules/core/remove_unregistered.py` |
| `commands.share_limits=true` | scheduled runs apply share limits; groups with cleanup / Remove actions remove torrents | `modules/core/share_limits.py` |
| `settings.rem_unregistered_max_torrents=0` | no per-tracker cap on unregistered removals per run (`> 0` check) | `modules/core/remove_unregistered.py` |
| `commands.rem_orphaned=true` | moves orphaned files out of the download dir (deleted per `orphaned`) | `modules/core/remove_orphaned.py` |
| `share_limits.<group>.cleanup=true` | removes torrents **and deletes their contents** once limits are met | sample comment, `modules/core/share_limits.py` |
| `share_limits.<group>.share_limit_action=RemoveWithContent` | qBittorrent removes torrents and deletes files, bypassing the recycle bin | `SHARE_LIMIT_ACTIONS`, `DESTRUCTIVE_SHARE_LIMIT_ACTIONS` |
| `share_limits.<group>.share_limit_action=Remove` | qBittorrent removes torrents (files kept) | same |
| `recyclebin.enabled=false` | deleted files are removed permanently, not moved to the recycle bin | sample |
| `recyclebin.empty_after_x_days=0` | recycle bin emptied on every run | sample |
| `orphaned.empty_after_x_days=0` | orphaned files deleted immediately (`remove_orphaned.py`: `mode = "delete"`) | `modules/core/remove_orphaned.py` |
| `orphaned.max_orphaned_files_to_delete=-1` | no limit on orphaned deletions per run | sample |

## Not available through the API

- No stats/history route: the summary shows only the last scheduled run's result
  (`health_details.application.last_run_result`).
- No pause/resume of the schedule (see above); commands cannot be toggled as jobs.
- YAML comments: `save_preserving_format` keeps formatting where it can; the owner accepted any loss.
