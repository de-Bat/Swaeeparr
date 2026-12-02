"""Cleanuparr (download-queue cleaner) adapter, built against the v2.11.3 source.

Routes, payloads and auth are recorded in docs/superpowers/notes/cleanuparr-api.md.
"""

import copy
from datetime import datetime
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
    get_path,
)

SERVICE = "cleanuparr"

# settings section -> the fields its PUT stores (None = the whole section as returned by GET)
SECTIONS: dict[str, tuple[str, ...] | None] = {
    "general": None,
    "queue_cleaner": None,
    "malware_blocker": None,
    # GET also returns per-client rules ("clients"); those have their own routes and are not exposed
    "download_cleaner": ("enabled", "cronExpression", "useAdvancedScheduling", "ignoredDownloads"),
    "blacklist_sync": None,
}

# fields Sweeparr never shows or edits; a save still sends the live values back unchanged.
# general.auth holds Cleanuparr's auth bypass (trusted networks, no auth for local addresses).
HIDDEN: dict[str, tuple[str, ...]] = {"general": ("auth",)}

# job name (GET /api/jobs) -> settings section holding its `enabled` flag
JOB_SECTIONS = {
    "QueueCleaner": "queue_cleaner",
    "MalwareBlocker": "malware_blocker",
    "DownloadCleaner": "download_cleaner",
    "BlacklistSynchronizer": "blacklist_sync",
}
JOB_NAMES = {
    "QueueCleaner": "Queue cleaner",
    "MalwareBlocker": "Malware blocker",
    "DownloadCleaner": "Download cleaner",
    "BlacklistSynchronizer": "Blacklist sync",
    "SeekerJob": "Seeker",
    "CustomFormatScoreSyncer": "Custom format score sync",
}
NOT_TRIGGERABLE = {"SeekerJob"}  # Cleanuparr refuses manual triggers of the Seeker
# jobs that remove downloads when dry run is off -> what they remove (Blacklist sync only pushes
# patterns to qBittorrent; the score syncer and Seeker never remove anything)
DELETING_JOBS = {
    "QueueCleaner": "remove stalled and failed downloads from your arrs and download clients",
    "MalwareBlocker": "remove downloads with blocked files from your arrs and download clients",
    "DownloadCleaner": "remove finished seeding downloads from your download clients",
}

_BLOCKLIST = {"enabled": "bool", "blocklistType": "str", "blocklistPath": "null"}


def _merge(base: dict, changes: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class CleanuparrTool:
    tool_id: ClassVar[str] = "cleanuparr"
    name: ClassVar[str] = "Cleanuparr"
    supported_major: ClassVar[int] = 2
    needs_login: ClassVar[bool] = False  # every route accepts the X-Api-Key header
    # shape_of() of the v2.11.3 settings fixtures (tests/fixtures/cleanuparr/*.json)
    settings_shape: ClassVar[dict] = {
        "general": {
            "displaySupportBanner": "bool",
            "dryRun": "bool",
            "httpMaxRetries": "int",
            "httpTimeout": "int",
            "httpCertificateValidation": "str",
            "httpSendUserAgent": "bool",
            "statusCheckEnabled": "bool",
            "ignoredDownloads": ["str"],
            "connectivityCheckEnabled": "bool",
            "connectivityCheckUrls": ["str"],
            "strikeInactivityWindowHours": "int",
            "historyRetentionDays": "int",
            "log": {
                "level": "str",
                "rollingSizeMB": "int",
                "retainedFileCount": "int",
                "timeLimitHours": "int",
                "archiveEnabled": "bool",
                "archiveRetainedCount": "int",
                "archiveTimeLimitHours": "int",
            },
        },
        "queue_cleaner": {
            "enabled": "bool",
            "cronExpression": "str",
            "useAdvancedScheduling": "bool",
            "failedImport": {
                "maxStrikes": "int",
                "ignorePrivate": "bool",
                "deletePrivate": "bool",
                "skipIfNotFoundInClient": "bool",
                "patterns": ["str"],
                "patternMode": "str",
                "changeCategory": "bool",
                "forceImport": "bool",
                "forceImportMaxTries": "int",
            },
            "ignoredDownloads": ["str"],
            "processNoContentId": "bool",
            "downloadingMetadataMaxStrikes": "int",
            "errored": {
                "maxStrikes": "int",
                "ignorePrivate": "bool",
                "deletePrivate": "bool",
                "changeCategory": "bool",
            },
        },
        "malware_blocker": {
            "enabled": "bool",
            "cronExpression": "str",
            "useAdvancedScheduling": "bool",
            "ignorePrivate": "bool",
            "deletePrivate": "bool",
            "processNoContentId": "bool",
            "deleteIfAnyFileBlocked": "bool",
            "sonarr": {**_BLOCKLIST, "blocklistPath": "str"},
            "radarr": _BLOCKLIST,
            "lidarr": _BLOCKLIST,
            "readarr": _BLOCKLIST,
            "whisparr": _BLOCKLIST,
            "sportarr": _BLOCKLIST,
            "lazyLibrarian": _BLOCKLIST,
            "chaptarr": _BLOCKLIST,
            "ignoredDownloads": ["str"],
        },
        "download_cleaner": {
            "enabled": "bool",
            "cronExpression": "str",
            "useAdvancedScheduling": "bool",
            "ignoredDownloads": ["str"],
        },
        "blacklist_sync": {"enabled": "bool", "cronExpression": "str", "blacklistPath": "null"},
    }
    destructive_fields: ClassVar[dict[str, str]] = {
        "general.dryRun=false": (
            "Dry run off: Cleanuparr will really remove downloads from your arrs and download clients,"
            " and purges its stored dry-run history"
        ),
        "queue_cleaner.failedImport.deletePrivate=true": (
            "Queue cleaner will delete private torrents with failed imports from the download client"
        ),
        "queue_cleaner.errored.deletePrivate=true": (
            "Queue cleaner will delete errored private torrents from the download client"
        ),
        "malware_blocker.deletePrivate=true": (
            "Malware blocker will delete blocked private torrents from the download client"
        ),
        "malware_blocker.deleteIfAnyFileBlocked=true": (
            "Malware blocker will remove a whole download when any one of its files is blocked"
        ),
    }

    def __init__(self, http: httpx.AsyncClient, cfg: ToolConfig) -> None:
        self._client = ToolClient(http, cfg.url or "", api_key=cfg.api_key, service=SERVICE)

    # --- reads ---------------------------------------------------------------------------

    async def _version(self) -> str | None:
        data = await self._client.json("GET", "/api/status")
        return ((data or {}).get("application") or {}).get("version")

    async def _section(self, section: str) -> dict:
        data = await self._client.json("GET", f"/api/configuration/{section}")
        if not isinstance(data, dict):
            raise UpstreamError(SERVICE, 200, f"unexpected {section} settings payload")
        return data

    async def _settings(self) -> dict:
        values = {}
        for section, stored in SECTIONS.items():
            data = await self._section(section)
            visible = {k: data[k] for k in stored if k in data} if stored else data
            values[section] = {k: v for k, v in visible.items() if k not in HIDDEN.get(section, ())}
        return values

    async def test(self) -> str:
        return f"{self.name} {await self._version() or 'unknown version'}"

    async def status(self) -> ToolStatus:
        version = await self._version()
        jobs_raw = await self._client.json("GET", "/api/jobs") or []
        settings = await self._settings()
        supported = _major(version) == self.supported_major

        jobs = []
        for job in jobs_raw:
            job_id = job.get("name", "")
            section = JOB_SECTIONS.get(job_id)
            jobs.append(
                ToolJob(
                    id=job_id,
                    name=JOB_NAMES.get(job_id, job_id),
                    enabled=settings[section].get("enabled") if section else None,
                    can_toggle=section is not None,
                    can_run=job_id not in NOT_TRIGGERABLE,
                )
            )
        previous = [j["previousRunTime"] for j in jobs_raw if j.get("previousRunTime")]
        upcoming = [j["nextRunTime"] for j in jobs_raw if j.get("nextRunTime")]
        return ToolStatus(
            reachable=True,
            version=version,
            supported=supported,
            writable=supported,
            dry_run=settings["general"].get("dryRun"),
            running=any(j.get("status") == "Running" for j in jobs_raw),
            last_run=max(previous, key=_time) if previous else None,
            next_run=min(upcoming, key=_time) if upcoming else None,
            last_result=None,
            jobs=jobs,
        )

    async def summary(self, hours: int) -> ToolSummary:
        data = await self._client.json(
            "GET", "/api/v2/stats", params={"hours": hours, "includeDryRun": "false"}
        ) or {}

        def total(key: str) -> int:
            return int((data.get(key) or {}).get("total") or 0)

        return ToolSummary(
            stats=[
                ToolStat("Removed downloads", total("removals"), "number"),
                ToolStat("Strikes", total("strikes"), "number"),
                ToolStat("Cleaned downloads", total("cleaned"), "number"),
            ]
        )

    # --- actions -------------------------------------------------------------------------

    async def _trigger(self, job_id: str) -> str:
        data = await self._client.json("POST", f"/api/jobs/{job_id}/trigger")
        return (data or {}).get("message") or f"{job_id} triggered"

    async def run(self, job_id: str | None) -> str:
        if job_id is not None:
            if job_id not in JOB_NAMES or job_id in NOT_TRIGGERABLE:
                raise UpstreamError(SERVICE, 400, f"job '{job_id}' can't be run from Sweeparr")
            return await self._trigger(job_id)
        # "all jobs" = the cleaning jobs that are switched on in Cleanuparr; disabled ones stay off
        settings = await self._settings()
        enabled = [job for job, section in JOB_SECTIONS.items() if settings[section].get("enabled")]
        for job in enabled:
            await self._trigger(job)
        return f"Triggered: {', '.join(JOB_NAMES[j] for j in enabled)}" if enabled else "No jobs are enabled"

    async def set_job_enabled(self, job_id: str, on: bool) -> None:
        section = JOB_SECTIONS.get(job_id)
        if section is None:
            raise UpstreamError(SERVICE, 400, f"job '{job_id}' can't be switched on or off from Sweeparr")
        saved = await self.put_settings({section: {"enabled": on}})
        if saved.mismatches:
            raise UpstreamError(SERVICE, 200, f"{self.name} did not store {job_id} enabled={on}")

    async def confirm_for_job(self, job_id: str | None, enabled: bool | None) -> list[str]:
        if enabled is False:
            return []
        settings = await self._settings()
        if settings["general"].get("dryRun") is True:
            return []  # unknown dry run = confirm
        if job_id is None:  # "all jobs" runs the enabled cleaning jobs
            jobs = [j for j, section in JOB_SECTIONS.items() if settings[section].get("enabled")]
        else:
            jobs = [job_id]
        verb = "Turning on" if enabled else "Running"
        return [
            f"{verb} {JOB_NAMES[j]}: dry run is off, so Cleanuparr will really {DELETING_JOBS[j]}"
            for j in jobs
            if j in DELETING_JOBS
        ]

    async def get_settings(self) -> SettingsResult:
        values = await self._settings()
        # switching on a cleaning job while dry run is off (or unknown) removes downloads for real
        fields = dict(type(self).destructive_fields)
        if values["general"].get("dryRun") is not True:
            for job, effect in DELETING_JOBS.items():
                fields[f"{JOB_SECTIONS[job]}.enabled=true"] = (
                    f"{JOB_NAMES[job]} on while dry run is off: Cleanuparr will really {effect}"
                )
        self.destructive_fields = fields
        return SettingsResult(values=values, writable=True, reason=None)

    async def put_settings(self, changes: dict) -> SaveResult:
        unknown = [s for s in changes if s not in SECTIONS]
        if unknown:
            raise UpstreamError(SERVICE, 400, f"unknown settings section: {', '.join(unknown)}")
        hidden = [f"{s}.{k}" for s, fields in changes.items() for k in fields if k in HIDDEN.get(s, ())]
        if hidden:
            raise UpstreamError(SERVICE, 400, f"not editable from Sweeparr: {', '.join(hidden)}")
        for section, section_changes in changes.items():
            # each PUT replaces the whole section: send the current values with the changes applied
            current = await self._section(section)
            stored = SECTIONS[section]
            if stored:
                current = {k: current[k] for k in stored if k in current}
            await self._client.json(
                "PUT", f"/api/configuration/{section}", json=_merge(current, section_changes)
            )
        values = await self._settings()
        mismatches = [
            path for path, sent in flatten(changes).items() if not _same(get_path(values, path), sent)
        ]
        return SaveResult(values=values, mismatches=mismatches)


def _same(stored: Any, sent: Any) -> bool:
    if isinstance(stored, bool) or isinstance(sent, bool):
        return stored is sent
    return stored == sent
