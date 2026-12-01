import ToolSettingsShell, { type FieldSpecs, SettingsSection } from "./ToolSettingsShell";

// Sections the adapter exposes (backend/sweeparr/tools/cleanuparr.py SECTIONS), in Cleanuparr's order.
const SECTIONS: [string, string][] = [
  ["general", "General"],
  ["queue_cleaner", "Queue cleaner"],
  ["malware_blocker", "Malware blocker"],
  ["download_cleaner", "Download cleaner"],
  ["blacklist_sync", "Blacklist sync"],
];

const CRON = { label: "Schedule (cron)", help: "Quartz cron expression for when the job runs." };
const ADVANCED = { label: "Advanced scheduling", help: "Use the cron expression instead of the simple interval." };
const IGNORED = { label: "Ignored downloads", help: "Hashes, tags or categories to leave alone, one per line." };
const NO_CONTENT_ID = {
  label: "Process downloads without content id",
  help: "Also check downloads the arr can't match to a movie or episode.",
};

const SPECS: FieldSpecs = {
  "general.displaySupportBanner": { label: "Support banner", help: "Show the support banner in Cleanuparr." },
  "general.dryRun": { label: "Dry run", help: "Simulate cleaning: log what would be removed without removing it." },
  "general.httpMaxRetries": { label: "HTTP retries", help: "Retries for failed calls to arrs and download clients." },
  "general.httpTimeout": { label: "HTTP timeout (seconds)", help: "How long to wait for an arr or download client." },
  "general.httpCertificateValidation": {
    label: "Certificate validation",
    help: "Check HTTPS certificates of arrs and download clients.",
    options: ["Enabled", "DisabledForLocalAddresses", "Disabled"],
  },
  "general.httpSendUserAgent": { label: "Send user agent", help: "Identify as Cleanuparr in HTTP requests." },
  "general.statusCheckEnabled": { label: "Status check", help: "Check whether a newer Cleanuparr version exists." },
  "general.ignoredDownloads": IGNORED,
  "general.connectivityCheckEnabled": {
    label: "Connectivity check",
    help: "Pause cleaning while the internet connection is down.",
  },
  "general.connectivityCheckUrls": { label: "Connectivity check URLs", help: "Addresses used to test the connection, one per line." },
  "general.strikeInactivityWindowHours": {
    label: "Strike inactivity window (hours)",
    help: "Strikes on a download expire after this long without a new one.",
  },
  "general.historyRetentionDays": { label: "History retention (days)", help: "How long Cleanuparr keeps its event history." },
  "general.log": { label: "Logging" },
  "general.log.level": {
    label: "Log level",
    help: "How much Cleanuparr writes to its log.",
    options: ["Verbose", "Debug", "Information", "Warning", "Error", "Fatal"],
  },
  "general.log.rollingSizeMB": { label: "Log file size (MB)", help: "Start a new log file at this size." },
  "general.log.retainedFileCount": { label: "Log files kept", help: "Number of old log files to keep." },
  "general.log.timeLimitHours": { label: "Log file age (hours)", help: "Start a new log file after this long." },
  "general.log.archiveEnabled": { label: "Archive logs", help: "Compress old log files instead of deleting them." },
  "general.log.archiveRetainedCount": { label: "Archives kept", help: "Number of log archives to keep." },
  "general.log.archiveTimeLimitHours": { label: "Archive age (hours)", help: "Delete log archives older than this." },

  "queue_cleaner.enabled": { label: "Enabled", help: "Run the queue cleaner on its schedule." },
  "queue_cleaner.cronExpression": CRON,
  "queue_cleaner.useAdvancedScheduling": ADVANCED,
  "queue_cleaner.failedImport": { label: "Failed imports" },
  "queue_cleaner.failedImport.maxStrikes": {
    label: "Max strikes",
    help: "Failed-import strikes before a download is removed (0 = off).",
  },
  "queue_cleaner.failedImport.ignorePrivate": { label: "Ignore private", help: "Never strike private-tracker downloads." },
  "queue_cleaner.failedImport.deletePrivate": {
    label: "Delete private from client",
    help: "Also delete removed private torrents from the download client.",
  },
  "queue_cleaner.failedImport.skipIfNotFoundInClient": {
    label: "Skip if not in client",
    help: "Leave downloads the download client doesn't know about.",
  },
  "queue_cleaner.failedImport.patterns": { label: "Message patterns", help: "Import messages to match, one per line." },
  "queue_cleaner.failedImport.patternMode": { label: "Pattern mode", help: "Whether the patterns include or exclude messages." },
  "queue_cleaner.failedImport.changeCategory": {
    label: "Change category",
    help: "Move the download to another category instead of deleting it.",
  },
  "queue_cleaner.failedImport.forceImport": { label: "Force import", help: "Try a forced import before striking." },
  "queue_cleaner.failedImport.forceImportMaxTries": { label: "Force import tries", help: "Forced import attempts per download." },
  "queue_cleaner.ignoredDownloads": IGNORED,
  "queue_cleaner.processNoContentId": NO_CONTENT_ID,
  "queue_cleaner.downloadingMetadataMaxStrikes": {
    label: "Metadata download strikes",
    help: "Strikes for downloads stuck fetching metadata (0 = off).",
  },
  "queue_cleaner.errored": { label: "Errored downloads" },
  "queue_cleaner.errored.maxStrikes": { label: "Max strikes", help: "Strikes before an errored download is removed (0 = off)." },
  "queue_cleaner.errored.ignorePrivate": { label: "Ignore private", help: "Never strike private-tracker downloads." },
  "queue_cleaner.errored.deletePrivate": {
    label: "Delete private from client",
    help: "Also delete removed private torrents from the download client.",
  },
  "queue_cleaner.errored.changeCategory": {
    label: "Change category",
    help: "Move the download to another category instead of deleting it.",
  },

  "malware_blocker.enabled": { label: "Enabled", help: "Run the malware blocker on its schedule." },
  "malware_blocker.cronExpression": CRON,
  "malware_blocker.useAdvancedScheduling": ADVANCED,
  "malware_blocker.ignorePrivate": { label: "Ignore private", help: "Never block files of private-tracker downloads." },
  "malware_blocker.deletePrivate": {
    label: "Delete private from client",
    help: "Also delete blocked private torrents from the download client.",
  },
  "malware_blocker.processNoContentId": NO_CONTENT_ID,
  "malware_blocker.deleteIfAnyFileBlocked": {
    label: "Remove if any file is blocked",
    help: "Remove the whole download when one of its files matches the blocklist.",
  },
  "malware_blocker.ignoredDownloads": IGNORED,
  "malware_blocker.sonarr": { label: "Sonarr blocklist" },
  "malware_blocker.radarr": { label: "Radarr blocklist" },
  "malware_blocker.lidarr": { label: "Lidarr blocklist" },
  "malware_blocker.readarr": { label: "Readarr blocklist" },
  "malware_blocker.whisparr": { label: "Whisparr blocklist" },
  "malware_blocker.sportarr": { label: "Sportarr blocklist" },
  "malware_blocker.lazyLibrarian": { label: "LazyLibrarian blocklist" },
  "malware_blocker.chaptarr": { label: "Chaptarr blocklist" },
  "malware_blocker.*.enabled": { label: "Enabled", help: "Check this arr's downloads against the blocklist." },
  "malware_blocker.*.blocklistType": {
    label: "Blocklist type",
    help: "Blacklist blocks listed patterns; whitelist allows only them.",
    options: ["Blacklist", "Whitelist"],
  },
  "malware_blocker.*.blocklistPath": { label: "Blocklist path", help: "File path or URL of the pattern list." },

  "download_cleaner.enabled": { label: "Enabled", help: "Run the download cleaner on its schedule." },
  "download_cleaner.cronExpression": CRON,
  "download_cleaner.useAdvancedScheduling": ADVANCED,
  "download_cleaner.ignoredDownloads": IGNORED,

  "blacklist_sync.enabled": { label: "Enabled", help: "Keep the download clients' blacklists in sync." },
  "blacklist_sync.cronExpression": { label: "Schedule (cron)", help: "Set by Cleanuparr; changes are not stored." },
  "blacklist_sync.blacklistPath": { label: "Blacklist path", help: "File path or URL of the blacklist to sync." },
};

export default function CleanuparrSettings() {
  return (
    <ToolSettingsShell
      toolId="cleanuparr"
      name="Cleanuparr"
      supportedMajor={2}
      render={(ctx) =>
        SECTIONS.map(([key, title]) => (
          <SettingsSection key={key} ctx={ctx} specs={SPECS} path={[key]} title={title} />
        ))
      }
    />
  );
}
