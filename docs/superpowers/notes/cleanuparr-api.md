# Cleanuparr API notes (for the Sweeparr adapter)

**Source:** GitHub `Cleanuparr/Cleanuparr`, release tag **v2.11.3** (latest stable, published 2026-11-29),
commit `3b6cade96cabf2b585ed5eed7a87edfad9468506`. **Major: 2** (`supported_major = 2`).

Everything below was read from that release's source code, **not** from a live instance (none
available). Paths are relative to `code/backend/` in the repo unless they start with `frontend/`
(relative to `code/`). Verify against a real instance on first run.

## Serialization

- ASP.NET Core MVC defaults: **camelCase** property names in responses; requests are
  case-insensitive (`Cleanuparr.Api/Json/CleanuparrJsonConfiguration.cs`, `PropertyNameCaseInsensitive = true`).
- Enums are strings with their C# names (`JsonStringEnumConverter`, no naming policy), e.g.
  `"Enabled"`, `"Information"`, `"Blacklist"`, `"Include"`.
- `TimeSpan` values are strings (`"01:02:03"`), `DateTimeOffset` values ISO-8601.
- Unknown routes outside `/api` fall back to the SPA `index.html` (`Cleanuparr.Api/DependencyInjection/ApiDI.cs`,
  `MapFallback`), so a wrong base URL answers **200 `text/html`**; the adapter treats that as an error.

## Auth

| Item | Finding | Source |
|---|---|---|
| Scheme selector | Policy scheme "Smart": a request with an `X-Api-Key` header (or `?apikey=`) goes to the API-key handler; an `Authorization` header goes to JWT bearer; anything else goes to the trusted-network handler | `Cleanuparr.Api/DependencyInjection/AuthDI.cs` |
| Default/fallback policy | `RequireAuthenticatedUser()` for every endpoint, no per-scheme restriction | `AuthDI.cs` (`DefaultPolicy` = `FallbackPolicy`) |
| API key check | Header `X-Api-Key`, matched against the user's `ApiKey` where `SetupCompleted` | `Cleanuparr.Api/Auth/ApiKeyAuthenticationHandler.cs`, `Cleanuparr.Api/Auth/ApiKeyAuthenticationDefaults.cs` |
| Per-route restrictions | None: every controller used below is plain `[Authorize]`; no route checks the `auth_method` claim | grep of `Cleanuparr.Api/Controllers/`, `Cleanuparr.Api/Features/*/Controllers/` |
| Bad/missing key | 401 | `ApiKeyAuthenticationHandler.cs` (`AuthenticateResult.Fail`) |
| Login route (not needed) | `POST /api/auth/login` (JWT, optional 2FA) | `Cleanuparr.Api/Features/Auth/Controllers/AuthController.cs` |

**Conclusion: the API key header is accepted on every route the adapter uses, so `needs_login = False`.**
The key is shown in Cleanuparr's account settings (`GET /api/account/api-key`, `Cleanuparr.Api/Features/Auth/Controllers/AccountController.cs`).

## Version / status

| Route | Response (used fields) | Source |
|---|---|---|
| `GET /api/status` | `{"application": {"version": "2.11.3.0", "startTime", "upTime", "memoryUsageMB", "processorTime"}, "mediaManagers": {"Sonarr": {"instanceCount": 1}, ...}}`. `version` is the 4-part assembly version, set from the release via `/p:Version` (`code/Dockerfile`) | `Cleanuparr.Api/Controllers/StatusController.cs`, `Cleanuparr.Api/Features/Status/Contracts/Responses/*.cs` |

## Stats

| Route | Response | Source |
|---|---|---|
| `GET /api/v2/stats?hours=<1..8760>&includeDryRun=false` | `{events:{total,byType,bySeverity}, strikes:{total,byType,recovered}, removals:{total,byReason}, cleaned:{total,byReason}, searches:{...}, jobs:{total,completed,failed,byType:{<JobName>:{total,completed,failed,lastRunAt,nextRunAt}}}, health:{...}, timeframeHours, generatedAt}` | `Cleanuparr.Api/Controllers/StatsV2Controller.cs`, `Cleanuparr.Infrastructure/Stats/*.cs` |

The design doc's `GET /api/stats` (params `includeEvents`, `includeStrikes`) **does not exist in
v2.11.3**; only `/api/v2/stats` (and `/api/v2/stats/timeline`). **There is no freed-bytes figure** in
the stats payload. Dry-run activity is excluded by default.

The Sweeparr summary uses `removals.total` (Removed downloads), `strikes.total` (Strikes) and
`cleaned.total` (Cleaned downloads).

## Jobs

| Action | Route | Notes | Source |
|---|---|---|---|
| List | `GET /api/jobs` | `[{name, status, schedule, nextRunTime, previousRunTime, jobType}]`; `name` is the job class name: `QueueCleaner`, `MalwareBlocker`, `DownloadCleaner`, `BlacklistSynchronizer`, `SeekerJob`, `CustomFormatScoreSyncer`; `status` is one of `Scheduled`/`Paused`/`Complete`/`Error`/`Running`/`Not Scheduled`/`Unknown` | `Cleanuparr.Api/Controllers/JobsController.cs`, `Cleanuparr.Infrastructure/Services/JobManagementService.cs` (`GetAllJobs`), `Cleanuparr.Infrastructure/Models/JobInfo.cs`, `Cleanuparr.Api/Jobs/BackgroundJobManager.cs` (`AddJobWithoutTrigger`) |
| Trigger once | `POST /api/jobs/{jobType}/trigger` (no body) | `jobType` is the `JobType` enum: `QueueCleaner`, `MalwareBlocker`, `DownloadCleaner`, `BlacklistSynchronizer`, `CustomFormatScoreSyncer` (`Seeker` gives 400 "cannot be manually triggered"). 200 `{message}`; 400 if the job is missing | `JobsController.cs`, `Cleanuparr.Domain/Enums/JobType.cs` |
| Start with schedule | `POST /api/jobs/{jobType}/start` body `{schedule}` | scheduler only, does **not** persist `enabled`; not used | `JobsController.cs` |
| Change schedule | `PUT /api/jobs/{jobType}/schedule` | not used | `JobsController.cs` |
| Enable / disable | **no job route**; set `enabled` in the job's settings section and PUT the section; the controller then starts or stops the job (`UpdateJobSchedule`) | `Cleanuparr.Api/Features/QueueCleaner/Controllers/QueueCleanerConfigController.cs`, `.../MalwareBlocker/Controllers/MalwareBlockerConfigController.cs`, `.../DownloadCleaner/Controllers/DownloadCleanerConfigController.cs`, `.../BlacklistSync/Controllers/BlacklistSyncConfigController.cs` |

Job to settings section: `QueueCleaner` = `queue_cleaner`, `MalwareBlocker` = `malware_blocker`,
`DownloadCleaner` = `download_cleaner`, `BlacklistSynchronizer` = `blacklist_sync`. `SeekerJob` and
`CustomFormatScoreSyncer` are configured in the Seeker section, which the adapter does not expose:
they are listed but not toggleable; `CustomFormatScoreSyncer` can be triggered, `SeekerJob` cannot.

## Settings sections

Every PUT **replaces the whole section** (each field is assigned from the body; missing fields fall
back to the request record's defaults), so the adapter GETs the section, merges the changes and PUTs
the full section. PUT answers 200 `{message}`. All routes are under `api/configuration`.
Controller paths below are under `Cleanuparr.Api/Features/`.

| Section | GET / PUT | JSON shape (GET) | Source |
|---|---|---|---|
| `general` | `GET`/`PUT /api/configuration/general` | `displaySupportBanner` bool, **`dryRun` bool**, `httpMaxRetries` int, `httpTimeout` int, `httpCertificateValidation` str (`Enabled`/`DisabledForLocalAddresses`/`Disabled`), `httpSendUserAgent` bool, `statusCheckEnabled` bool, `ignoredDownloads` [str], `connectivityCheckEnabled` bool, `connectivityCheckUrls` [str], `strikeInactivityWindowHours` int, `historyRetentionDays` int, `log` {`level` str, `rollingSizeMB` int, `retainedFileCount` int, `timeLimitHours` int, `archiveEnabled` bool, `archiveRetainedCount` int, `archiveTimeLimitHours` int}, `auth` {`disableAuthForLocalAddresses` bool, `trustForwardedHeaders` bool, `trustedNetworks` [str]} | `General/Controllers/GeneralConfigController.cs`, `General/Contracts/Responses/GeneralConfigResponse.cs`, `General/Contracts/Requests/UpdateGeneralConfigRequest.cs` |
| `queue_cleaner` | `GET`/`PUT /api/configuration/queue_cleaner` | `enabled` bool, `cronExpression` str, `useAdvancedScheduling` bool, `failedImport` {`maxStrikes` int, `ignorePrivate` bool, **`deletePrivate` bool**, `skipIfNotFoundInClient` bool, `patterns` [str], `patternMode` str, `changeCategory` bool, `forceImport` bool, `forceImportMaxTries` int}, `ignoredDownloads` [str], `processNoContentId` bool, `downloadingMetadataMaxStrikes` int, `errored` {`maxStrikes` int, `ignorePrivate` bool, **`deletePrivate` bool**, `changeCategory` bool} | `QueueCleaner/Controllers/QueueCleanerConfigController.cs`, `QueueCleaner/Contracts/Responses/*.cs`, `QueueCleaner/Contracts/Requests/UpdateQueueCleanerConfigRequest.cs` |
| `malware_blocker` | `GET`/`PUT /api/configuration/malware_blocker` | `enabled` bool, `cronExpression` str, `useAdvancedScheduling` bool, `ignorePrivate` bool, **`deletePrivate` bool**, `processNoContentId` bool, **`deleteIfAnyFileBlocked` bool**, `sonarr`/`radarr`/`lidarr`/`readarr`/`whisparr`/`sportarr`/`lazyLibrarian`/`chaptarr` {`enabled` bool, `blocklistType` str (`Blacklist`/`Whitelist`), `blocklistPath` str or null}, `ignoredDownloads` [str] | `MalwareBlocker/Controllers/MalwareBlockerConfigController.cs`, `MalwareBlocker/Contracts/Responses/*.cs`, `MalwareBlocker/Contracts/Requests/UpdateMalwareBlockerConfigRequest.cs` |
| `download_cleaner` | `GET`/`PUT /api/configuration/download_cleaner` | `enabled` bool, `cronExpression` str, `useAdvancedScheduling` bool, `ignoredDownloads` [str], plus `clients` (per-client seeding rules / unlinked / dead-torrent / orphaned-files config). The PUT writes only the four global fields; per-client rules have their own CRUD routes (`/api/seeding-rules`, `/api/unlinked-config`, `/api/dead-torrent-config`, `/api/orphaned-files-config`), so the adapter exposes only the four global fields | `DownloadCleaner/Controllers/DownloadCleanerConfigController.cs`, `DownloadCleaner/Contracts/Requests/UpdateDownloadCleanerConfigRequest.cs` |
| `blacklist_sync` | `GET`/`PUT /api/configuration/blacklist_sync` | `enabled` bool, `cronExpression` str, `blacklistPath` str or null. The PUT writes only `enabled` and `blacklistPath` (`cronExpression` is read-only; a change to it is reported as a mismatch) | `BlacklistSync/Controllers/BlacklistSyncConfigController.cs`, `BlacklistSync/Contracts/Requests/UpdateBlacklistSyncConfigRequest.cs`, `BlacklistSync/Contracts/Responses/BlacklistSyncConfigResponse.cs` |

Not exposed (list-shaped CRUD with secrets, not flat forms): arr instances (`Arr/Controllers/ArrConfigController.cs`),
download clients (`DownloadClient/Controllers/DownloadClientController.cs`), notification providers
(`Notifications/Controllers/NotificationProvidersController.cs`), queue rules (`QueueCleaner/Controllers/QueueRulesController.cs`),
seeding rules (`DownloadCleaner/Controllers/SeedingRulesController.cs`), Seeker (`Seeker/Controllers/SeekerConfigController.cs`).

## Destructive fields

| Field = value | Effect | Source |
|---|---|---|
| `general.dryRun=false` | Cleanuparr really removes downloads (and purges dry-run history) | `General/Controllers/GeneralConfigController.cs` (`dryRunTurnedOff` triggers `RequestPurge`) |
| `queue_cleaner.failedImport.deletePrivate=true` | private torrents removed for failed imports are also deleted from the download client | `Cleanuparr.Persistence/Models/Configuration/QueueCleaner/FailedImportConfig.cs`; UI label "Delete Private from Client" (`frontend/src/app/features/settings/queue-cleaner/queue-cleaner.component.html`) |
| `queue_cleaner.errored.deletePrivate=true` | errored private torrents are deleted from the download client | `Cleanuparr.Persistence/Models/Configuration/QueueCleaner/ErroredConfig.cs`, `Cleanuparr.Infrastructure/Features/DownloadClient/TorrentDownloadService.cs` |
| `malware_blocker.deletePrivate=true` | blocked private torrents are deleted from the download client | `Cleanuparr.Persistence/Models/Configuration/MalwareBlocker/ContentBlockerConfig.cs`, `Cleanuparr.Infrastructure/Features/DownloadClient/Deluge/DelugeServiceCB.cs` (`staysInClient`) |
| `malware_blocker.deleteIfAnyFileBlocked=true` | the whole download is removed when any one file matches the blocklist | `Cleanuparr.Infrastructure/Features/DownloadClient/DownloadService.cs` |

Per-client seeding rules carry `deleteSourceFiles` (`Cleanuparr.Persistence/Models/Configuration/DownloadCleaner/*SeedingRule.cs`),
but the adapter does not expose those rules.
