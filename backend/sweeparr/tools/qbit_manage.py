"""qbit_manage (qBittorrent cleanup) adapter, built against the v5.0.0 source.

Routes, payloads, auth and the config sections are recorded in docs/superpowers/notes/qbit-manage-api.md.
The config is exchanged as JSON (qbit_manage parses and writes the YAML itself); a PUT replaces the
whole file, so the adapter edits the rendered keys in place and sends every other section back as read.
"""

import copy
from typing import Any, ClassVar

import httpx

from sweeparr.http import UpstreamError
from sweeparr.tools.base import (
    SaveResult,
    SettingsResult,
    ToolClient,
    ToolConfig,
    ToolJob,
    ToolStat,
    ToolStatus,
    ToolSummary,
    _major,
    flatten,
    format_value,
    get_path,
)

SERVICE = "qbit_manage"

# run-command commands (modules/web_api.py `_execute_command`), in qbit_manage's run order
COMMANDS: dict[str, str] = {
    "recheck": "Recheck paused torrents",
    "cat_update": "Update categories",
    "tag_update": "Update tags",
    "rem_unregistered": "Remove unregistered torrents",
    "tag_tracker_error": "Tag tracker errors",
    "rem_orphaned": "Remove orphaned files",
    "tag_nohardlinks": "Tag no-hardlink torrents",
    "share_limits": "Apply share limits",
}

# "null" = the value may be a string or a number (time expressions like "90d" or minutes)
_COMMANDS_SHAPE = {
    "dry_run": "bool",
    **{name: "bool" for name in COMMANDS},
    "skip_qb_version_check": "bool",
    "skip_cleanup": "bool",
}
_SETTINGS_SHAPE = {
    "force_auto_tmm": "bool",
    "force_auto_tmm_ignore_tags": ["str"],
    "tracker_error_tag": "str",
    "nohardlinks_tag": "str",
    "stalled_tag": "str",
    "private_tag": "str",
    "share_limits_tag": "str",
    "share_limits_min_seeding_time_tag": "str",
    "share_limits_min_num_seeds_tag": "str",
    "share_limits_last_active_tag": "str",
    "cat_filter_completed": "bool",
    "share_limits_filter_completed": "bool",
    "tag_nohardlinks_filter_completed": "bool",
    "rem_unregistered_filter_completed": "bool",
    "cat_update_all": "bool",
    "disable_qbt_default_share_limits": "bool",
    "tag_stalled_torrents": "bool",
    "rem_unregistered_ignore_list": ["str"],
    "rem_unregistered_grace_minutes": "int",
    "rem_unregistered_max_torrents": "int",
}
GROUP_SHAPE = {
    "priority": "int",
    "include_all_tags": ["str"],
    "include_any_tags": ["str"],
    "exclude_all_tags": ["str"],
    "exclude_any_tags": ["str"],
    "categories": ["str"],
    "min_torrent_size": "str",
    "max_torrent_size": "str",
    "max_ratio": "float",
    "max_seeding_time": "null",
    "max_last_active": "null",
    "min_seeding_time": "null",
    "min_last_active": "null",
    "limit_upload_speed": "int",
    "upload_speed_on_limit_reached": "int",
    "enable_group_upload_speed": "bool",
    "group_upload_speed_exclude_stopped": "bool",
    "reset_upload_speed_on_unmet_minimums": "bool",
    "cleanup": "bool",
    "resume_torrent_after_change": "bool",
    "add_group_to_tag": "bool",
    "min_num_seeds": "int",
    "custom_tag": "str",
    "share_limit_action": "str",
}
_RECYCLEBIN_SHAPE = {
    "enabled": "bool",
    "empty_after_x_days": "int",
    "save_torrents": "bool",
    "split_by_category": "bool",
}
_ORPHANED_SHAPE = {
    "empty_after_x_days": "int",
    "min_file_age_minutes": "int",
    "exclude_patterns": ["str"],
    "max_orphaned_files_to_delete": "int",
}
# rendered sections with fixed keys; share_limits holds the user's named groups (GROUP_SHAPE each).
# Not rendered, sent back as read: qbt (credentials), directory, cat, cat_change, tracker, nohardlinks,
# apprise, notifiarr, webhooks and anything else.
FIXED_SECTIONS = {
    "commands": _COMMANDS_SHAPE,
    "settings": _SETTINGS_SHAPE,
    "recyclebin": _RECYCLEBIN_SHAPE,
    "orphaned": _ORPHANED_SHAPE,
}
RENDERED = ("commands", "settings", "share_limits", "recyclebin", "orphaned")

# commands that remove torrents or files when dry run is off -> what they do (tag_nohardlinks only
# tags in v5: its cleanup moved to share limits; recheck only resumes)
DELETING_COMMANDS = {
    "rem_unregistered": "remove unregistered torrents and their files",
    "rem_orphaned": "move orphaned files out of the download folder (deleted per the orphaned settings)",
    "share_limits": "apply share limits: groups with cleanup on or a Remove action remove torrents",
}
CLEANUP_TEXT = (
    "This run will also empty old files from the recycle bin and orphaned folders (skip cleanup is off)"
)

DESTRUCTIVE_ACTIONS = ("Remove", "RemoveWithContent")  # config.py DESTRUCTIVE_SHARE_LIMIT_ACTIONS

RUN_TIMEOUT = httpx.Timeout(10.0, read=60.0)  # run-command answers when the run has finished


def _shape_for(groups: list[str]) -> dict:
    return {
        "commands": _COMMANDS_SHAPE,
        "settings": _SETTINGS_SHAPE,
        "share_limits": {group: GROUP_SHAPE for group in groups},
        "recyclebin": _RECYCLEBIN_SHAPE,
        "orphaned": _ORPHANED_SHAPE,
    }


def _group_destructive(group: str) -> dict[str, str]:
    where = f"Share-limit group '{group}'"
    return {
        f"share_limits.{group}.cleanup=true": (
            f"{where}: cleanup on — qbit_manage will remove torrents and delete their files "
            "once the share limits are met"
        ),
        f"share_limits.{group}.share_limit_action=RemoveWithContent": (
            f"{where}: qBittorrent will remove torrents and delete their files, bypassing the recycle bin"
        ),
        f"share_limits.{group}.share_limit_action=Remove": (
            f"{where}: qBittorrent will remove torrents when the share limits are met (files are kept)"
        ),
    }


def _section_view(raw: Any, shape: dict) -> dict:
    """Every known key (missing -> null, lists -> []); unknown keys kept so the shape guard sees them."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    for key, kind in shape.items():
        value = raw.get(key)
        if isinstance(kind, list):
            value = [] if value is None else [value] if isinstance(value, str) else value
        out[key] = value
    for key, value in raw.items():
        if key not in shape:
            out[key] = value
    return out


def _groups(data: dict) -> dict:
    groups = data.get("share_limits")
    return groups if isinstance(groups, dict) else {}


def _view(data: dict) -> dict:
    values = {section: _section_view(data.get(section), shape) for section, shape in FIXED_SECTIONS.items()}
    values["share_limits"] = {group: _section_view(raw, GROUP_SHAPE) for group, raw in _groups(data).items()}
    return {section: values[section] for section in RENDERED}


def _commands(data: dict) -> dict | None:
    """The config's commands section, or None when absent (the env commands decide)."""
    commands = data.get("commands")
    return commands if isinstance(commands, dict) else None


class QbitManageTool:
    tool_id: ClassVar[str] = "qbit_manage"
    name: ClassVar[str] = "qbit_manage"
    supported_major: ClassVar[int] = 5
    needs_login: ClassVar[bool] = False  # every /api route accepts the X-API-Key header
    # Fixed sections; get_settings() sets the instance's shape with one GROUP_SHAPE per live share-limit
    # group (group names are the user's own), so the guard and change validation follow the live groups.
    settings_shape: ClassVar[dict] = _shape_for([])
    destructive_fields: ClassVar[dict[str, str]] = {
        "commands.dry_run=false": "Dry run off: qbit_manage's scheduled runs will really change and delete torrents",
        "commands.rem_unregistered=true": (
            "Scheduled runs will remove unregistered torrents and their files from qBittorrent"
        ),
        "commands.share_limits=true": (
            "Scheduled runs will apply share limits: groups with cleanup on or a Remove action will remove torrents"
        ),
        "settings.rem_unregistered_max_torrents=0": (
            "No limit on how many unregistered torrents one run may remove per tracker"
        ),
        "commands.rem_orphaned=true": (
            "Scheduled runs will move orphaned files out of the download folder (deleted per the orphaned settings)"
        ),
        "recyclebin.enabled=false": (
            "Recycle bin off: files qbit_manage removes are deleted permanently instead of moved to the recycle bin"
        ),
        "recyclebin.empty_after_x_days=0": "The recycle bin will be emptied on every run",
        "orphaned.empty_after_x_days=0": "Orphaned files will be deleted immediately on every run",
        "orphaned.max_orphaned_files_to_delete=-1": "No limit on how many orphaned files one run may delete",
    }

    def __init__(self, http: httpx.AsyncClient, cfg: ToolConfig) -> None:
        self._client = ToolClient(http, cfg.url or "", api_key=cfg.api_key, service=SERVICE)
        self._http = http
        self._url = (cfg.url or "").rstrip("/")
        self._api_key = cfg.api_key or ""
        self._config_name: str | None = None

    # --- reads ---------------------------------------------------------------------------

    async def _version(self) -> str | None:
        data = await self._client.json("GET", "/api/version") or {}
        version = data.get("version")
        return version if isinstance(version, str) and version != "Unknown" else None

    async def _config_file(self) -> str:
        if self._config_name is None:
            data = await self._client.json("GET", "/api/configs") or {}
            name = data.get("default_config")
            if not isinstance(name, str) or not name:
                raise UpstreamError(SERVICE, 200, "no config file found")
            self._config_name = name
        return self._config_name

    async def _config(self) -> dict:
        """The whole config as qbit_manage returns it (secrets "<redacted>", env refs "!ENV X")."""
        name = await self._config_file()
        data = (await self._client.json("GET", f"/api/configs/{name}") or {}).get("data")
        if not isinstance(data, dict):
            raise UpstreamError(SERVICE, 200, f"unexpected {name} payload")
        return data

    def _learn_groups(self, data: dict) -> None:
        groups = list(_groups(data))
        self.settings_shape = _shape_for(groups)
        fields = dict(type(self).destructive_fields)
        for group in groups:
            fields.update(_group_destructive(group))
        self.destructive_fields = fields

    async def test(self) -> str:
        return f"{self.name} {await self._version() or 'unknown version'}"

    async def status(self) -> ToolStatus:
        version = await self._version()
        scheduler = await self._client.json("GET", "/api/scheduler") or {}
        health = (await self._client.json("GET", "/api/health_details") or {}).get("application") or {}
        commands = _commands(await self._config())
        supported = _major(version) == self.supported_major
        dry_run = commands.get("dry_run") if commands else None
        return ToolStatus(
            reachable=True,
            version=version,
            supported=supported,
            writable=supported,
            dry_run=dry_run if isinstance(dry_run, bool) else None,
            running=bool(scheduler.get("is_running")),
            last_run=health.get("last_run"),
            next_run=scheduler.get("next_run"),
            last_result=health.get("last_run_result"),
            jobs=[
                ToolJob(
                    id=command,
                    name=label,
                    enabled=bool(commands.get(command)) if commands else None,
                    can_toggle=False,  # no pause/resume route; scheduled commands are config settings
                    can_run=True,
                )
                for command, label in COMMANDS.items()
            ],
        )

    async def summary(self, hours: int) -> ToolSummary:
        # qbit_manage keeps no run history or stats over its API; only the last scheduled run's result
        health = (await self._client.json("GET", "/api/health_details") or {}).get("application") or {}
        return ToolSummary(stats=[ToolStat("Last scheduled run", health.get("last_run_result") or "none yet", "text")])

    # --- actions -------------------------------------------------------------------------

    async def _run_once(self, body: dict) -> dict | None:
        """POST run-command exactly once (a retry would queue a second run). None = still running."""
        try:
            resp = await self._http.request(
                "POST",
                f"{self._url}/api/run-command",
                headers={"X-API-Key": self._api_key},
                json=body,
                timeout=RUN_TIMEOUT,
            )
        except httpx.ReadTimeout:
            return None  # delivered; qbit_manage answers only when the run has finished
        except httpx.TransportError as exc:
            raise UpstreamError(SERVICE, 0, f"{type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 300:
            raise UpstreamError(SERVICE, resp.status_code, resp.text[:200])
        if "json" not in resp.headers.get("content-type", "").lower():
            raise UpstreamError(SERVICE, resp.status_code, "expected JSON")
        return resp.json()

    async def confirm_for_job(self, job_id: str | None, enabled: bool | None) -> list[str]:
        if enabled is not None:
            return []  # commands are not toggleable jobs (set_job_enabled refuses)
        if job_id is not None and job_id not in COMMANDS:
            return []  # run() refuses it
        commands = _commands(await self._config()) or {}
        # run() sends unknown dry_run / skip_cleanup as true: only an explicit false really acts
        if commands.get("dry_run") is not False:
            return []
        selected = _selected(commands, job_id)
        texts = [
            f"Running {COMMANDS[c]} now: dry run is off, so qbit_manage will really {DELETING_COMMANDS[c]}"
            for c in selected
            if c in DELETING_COMMANDS
        ]
        if selected and commands.get("skip_cleanup") is False:
            texts.append(CLEANUP_TEXT)
        return texts

    async def run(self, job_id: str | None) -> str:
        if job_id is not None and job_id not in COMMANDS:
            raise UpstreamError(SERVICE, 400, f"unknown qbit_manage command '{job_id}'")
        data = await self._config()
        commands = _commands(data) or {}
        selected = _selected(commands, job_id)
        if not selected:
            return "No commands are enabled in qbit_manage's config"
        # a web-API run ignores the config's commands section (dry_run, skip_cleanup, ...) and defaults
        # them to false: send the config's values; unknown dry_run / skip_cleanup = keep (no deletions)
        def flag(name: str, unknown: bool) -> bool:
            value = commands.get(name)
            return value if isinstance(value, bool) else unknown

        body = {
            "config_file": await self._config_file(),
            "commands": selected,
            "dry_run": flag("dry_run", True),
            "skip_cleanup": flag("skip_cleanup", True),
            "skip_qb_version_check": flag("skip_qb_version_check", False),
        }
        result = await self._run_once(body)
        if result is None:
            return f"Started {', '.join(selected)}; still running in qbit_manage"
        return result.get("message") or f"{', '.join(selected)}: {result.get('status', 'done')}"

    async def set_job_enabled(self, job_id: str, on: bool) -> None:
        raise UpstreamError(
            SERVICE, 400, "qbit_manage commands can't be switched on or off as jobs; change Settings → commands"
        )

    async def get_settings(self) -> SettingsResult:
        data = await self._config()
        self._learn_groups(data)
        dotted = [group for group in _groups(data) if "." in group]
        if dotted:
            reason = f"share-limit group '{dotted[0]}' has a '.' in its name — edit in qbit_manage"
            return SettingsResult(values=_view(data), writable=False, reason=reason)
        return SettingsResult(values=_view(data), writable=True, reason=None)

    async def put_settings(self, changes: dict) -> SaveResult:
        data = await self._config()
        unknown = [s for s in changes if s not in RENDERED]
        groups = _groups(data)
        unknown += [f"share_limits.{g}" for g in changes.get("share_limits") or {} if g not in groups]
        if unknown:
            raise UpstreamError(SERVICE, 400, f"unknown settings: {', '.join(unknown)}")
        if "commands" in changes and _commands(data) is None:
            raise UpstreamError(
                SERVICE, 400,
                "qbit_manage takes its commands from environment variables; "
                "add a commands section in qbit_manage first",
            )

        updated = copy.deepcopy(data)
        for section, section_changes in changes.items():
            if section == "share_limits":
                for group, group_changes in section_changes.items():
                    if not isinstance(updated["share_limits"].get(group), dict):
                        updated["share_limits"][group] = {}
                    updated["share_limits"][group].update(group_changes)
                    _check_share_limit_action(group, updated["share_limits"][group])
            else:
                if not isinstance(updated.get(section), dict):
                    updated[section] = {}
                updated[section].update(section_changes)

        name = await self._config_file()
        await self._client.json("PUT", f"/api/configs/{name}", json={"data": updated})

        stored = await self._config()
        self._learn_groups(stored)
        values = _view(stored)
        mismatches = [
            path for path, sent in flatten(changes).items() if not _same(get_path(values, path), sent)
        ]
        return SaveResult(values=values, mismatches=mismatches)


def _selected(commands: dict, job_id: str | None) -> list[str]:
    """The commands a run sends: the one asked for, or "all" = those switched on in the config."""
    if job_id is not None:
        return [job_id]
    return [c for c in COMMANDS if commands.get(c) is True]


def _check_share_limit_action(group: str, settings: dict) -> None:
    """qbit_manage refuses to start with cleanup on and a qBittorrent remove action (validate_share_limit_action)."""
    action = settings.get("share_limit_action")
    if settings.get("cleanup") is True and action in DESTRUCTIVE_ACTIONS:
        raise UpstreamError(
            SERVICE, 400,
            f"share-limit group '{group}': cleanup and share_limit_action={format_value(action)} are mutually "
            "exclusive (qbit_manage would reject the config)",
        )


def _same(stored: Any, sent: Any) -> bool:
    if isinstance(stored, bool) or isinstance(sent, bool):
        return stored is sent
    return stored == sent
