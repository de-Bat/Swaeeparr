import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend, conflictOf } from "../../../api";
import candStyles from "../../../candidates/Candidates.module.css";
import ConfirmDialog from "../../../components/ConfirmDialog";
import dialogStyles from "../../../components/ConfirmDialog.module.css";
import styles from "../Settings.module.css";
import ToolSettingsShell, {
  configKey,
  type FieldSpecs,
  isObj,
  SettingsSection,
  statusKey,
  type ToolConfigView,
} from "./ToolSettingsShell";

const TOOL = "qbit_manage";
const YAML_WARNING = "Saving from Sweeparr removes comments from qbit_manage's config.yml.";

const TAG = (what: string) => ({ label: `${what} tag`, help: `Tag qbit_manage adds to ${what.toLowerCase()} torrents.` });
const FILTER = (what: string) => ({
  label: `${what}: completed only`,
  help: `Only apply ${what.toLowerCase()} to completed torrents.`,
});
const TAGS = (which: string) => ({ label: `${which} tags`, help: "One tag per line." });

const SPECS: FieldSpecs = {
  "commands.dry_run": { label: "Dry run", help: "Scheduled runs only log what they would change." },
  "commands.recheck": { label: "Recheck", help: "Recheck paused torrents and resume completed ones." },
  "commands.cat_update": { label: "Update categories", help: "Set categories from the save path." },
  "commands.tag_update": { label: "Update tags", help: "Tag torrents by tracker." },
  "commands.rem_unregistered": { label: "Remove unregistered", help: "Remove torrents the tracker no longer knows." },
  "commands.tag_tracker_error": { label: "Tag tracker errors", help: "Tag torrents whose tracker reports an error." },
  "commands.rem_orphaned": { label: "Remove orphaned files", help: "Move files no torrent uses out of the download folder." },
  "commands.tag_nohardlinks": { label: "Tag no-hardlinks", help: "Tag torrents whose files have no hardlinks in the library." },
  "commands.share_limits": { label: "Apply share limits", help: "Apply the share-limit groups below." },
  "commands.skip_qb_version_check": { label: "Skip qBittorrent version check", help: "Run even on an untested qBittorrent." },
  "commands.skip_cleanup": { label: "Skip cleanup", help: "Don't empty the recycle bin and orphaned folders." },

  "settings.force_auto_tmm": { label: "Force automatic management", help: "Turn on qBittorrent's automatic torrent management." },
  "settings.force_auto_tmm_ignore_tags": TAGS("Automatic management ignore"),
  "settings.tracker_error_tag": TAG("Tracker error"),
  "settings.nohardlinks_tag": TAG("No-hardlinks"),
  "settings.stalled_tag": TAG("Stalled"),
  "settings.private_tag": TAG("Private"),
  "settings.share_limits_tag": { label: "Share-limit tag prefix", help: "Prefix of the tag naming a torrent's share-limit group." },
  "settings.share_limits_min_seeding_time_tag": TAG("Min seeding time"),
  "settings.share_limits_min_num_seeds_tag": TAG("Min seeds"),
  "settings.share_limits_last_active_tag": TAG("Last active"),
  "settings.cat_filter_completed": FILTER("Category update"),
  "settings.share_limits_filter_completed": FILTER("Share limits"),
  "settings.tag_nohardlinks_filter_completed": FILTER("No-hardlinks tagging"),
  "settings.rem_unregistered_filter_completed": FILTER("Unregistered removal"),
  "settings.cat_update_all": { label: "Update all categories", help: "Also recategorize torrents that already have one." },
  "settings.disable_qbt_default_share_limits": {
    label: "Disable qBittorrent share limits",
    help: "Let qbit_manage's groups replace qBittorrent's global limits.",
  },
  "settings.tag_stalled_torrents": { label: "Tag stalled torrents", help: "Tag downloads that are stalled." },
  "settings.rem_unregistered_ignore_list": {
    label: "Unregistered ignore list",
    help: "Tracker messages never treated as unregistered, one per line.",
  },
  "settings.rem_unregistered_grace_minutes": {
    label: "Unregistered grace (minutes)",
    help: "Wait this long after a torrent is added before removing it.",
  },
  "settings.rem_unregistered_max_torrents": {
    label: "Unregistered removal limit",
    help: "Most torrents one run may remove as unregistered.",
  },

  "share_limits.*.priority": { label: "Priority", help: "Lower numbers are matched first." },
  "share_limits.*.include_all_tags": TAGS("Include all"),
  "share_limits.*.include_any_tags": TAGS("Include any"),
  "share_limits.*.exclude_all_tags": TAGS("Exclude all"),
  "share_limits.*.exclude_any_tags": TAGS("Exclude any"),
  "share_limits.*.categories": { label: "Categories", help: "Categories in this group, one per line." },
  "share_limits.*.min_torrent_size": { label: "Min torrent size", help: 'Smallest torrent in the group, e.g. "1GB".' },
  "share_limits.*.max_torrent_size": { label: "Max torrent size", help: 'Largest torrent in the group, e.g. "40GB".' },
  "share_limits.*.max_ratio": { label: "Max ratio", help: "Stop seeding at this ratio (-1 = no limit)." },
  "share_limits.*.max_seeding_time": {
    label: "Max seeding time",
    help: 'Stop seeding after this long: "90d", "12h" or minutes (-1 = no limit).',
    kind: "time",
  },
  "share_limits.*.max_last_active": {
    label: "Max last active",
    help: "Act only on torrents inactive this long (-1 = no limit).",
    kind: "time",
  },
  "share_limits.*.min_seeding_time": {
    label: "Min seeding time",
    help: "Seed at least this long before limits apply.",
    kind: "time",
  },
  "share_limits.*.min_last_active": {
    label: "Min last active",
    help: "Act only on torrents inactive at least this long.",
    kind: "time",
  },
  "share_limits.*.limit_upload_speed": { label: "Upload limit (KiB/s)", help: "Upload speed per torrent (-1 = no limit)." },
  "share_limits.*.upload_speed_on_limit_reached": {
    label: "Upload limit when reached (KiB/s)",
    help: "Upload speed once the share limits are met (0 = unchanged).",
  },
  "share_limits.*.enable_group_upload_speed": {
    label: "Shared group upload limit",
    help: "Split the upload limit across the whole group.",
  },
  "share_limits.*.group_upload_speed_exclude_stopped": {
    label: "Exclude stopped from group limit",
    help: "Don't count stopped torrents when splitting the group limit.",
  },
  "share_limits.*.reset_upload_speed_on_unmet_minimums": {
    label: "Reset upload speed below minimums",
    help: "Lift the limit while minimum seeding isn't met.",
  },
  "share_limits.*.cleanup": { label: "Cleanup", help: "Remove torrents and delete their files once limits are met." },
  "share_limits.*.resume_torrent_after_change": { label: "Resume after change", help: "Resume torrents after the limits change." },
  "share_limits.*.add_group_to_tag": { label: "Add group tag", help: "Tag torrents with their share-limit group." },
  "share_limits.*.min_num_seeds": { label: "Min seeds", help: "Act only when at least this many seeds remain." },
  "share_limits.*.custom_tag": { label: "Custom tag", help: "Tag to use instead of the group name." },
  "share_limits.*.share_limit_action": {
    label: "Share limit action",
    help: "What qBittorrent does once the limits are met.",
    options: ["Default", "Stop", "Remove", "RemoveWithContent", "EnableSuperSeeding"],
  },

  "recyclebin.enabled": { label: "Enabled", help: "Move deleted files to the recycle bin instead of deleting them." },
  "recyclebin.empty_after_x_days": { label: "Empty after (days)", help: "Delete recycled files after this many days (0 = every run)." },
  "recyclebin.save_torrents": { label: "Save torrent files", help: "Keep the .torrent files with recycled data." },
  "recyclebin.split_by_category": { label: "Split by category", help: "Keep a recycle bin per category folder." },

  "orphaned.empty_after_x_days": { label: "Empty after (days)", help: "Delete orphaned files after this many days (0 = at once)." },
  "orphaned.min_file_age_minutes": { label: "Min file age (minutes)", help: "Ignore files newer than this." },
  "orphaned.exclude_patterns": { label: "Exclude patterns", help: "Glob patterns never treated as orphaned, one per line." },
  "orphaned.max_orphaned_files_to_delete": {
    label: "Max files per run",
    help: "Stop if a run finds more orphaned files (-1 = no limit).",
  },
};

interface Job {
  id: string;
  name: string;
  canRun: boolean;
}

function RunDialog({ onClose }: { onClose: () => void }) {
  const status = useQuery({
    queryKey: statusKey(TOOL),
    queryFn: () => apiGet<{ jobs: Job[] }>(`/tools/${TOOL}/status`),
  });
  // a run that really deletes (dry run off) comes back 409 needsConfirm: resent with the texts
  const [confirm, setConfirm] = useState<{ jobId: string | null; texts: string[] } | null>(null);
  const run = useMutation({
    mutationFn: (v: { jobId: string | null; confirmed?: string[] }) =>
      apiSend<{ message: string }>("POST", `/tools/${TOOL}/run`, v.confirmed ? v : { jobId: v.jobId }),
    onSuccess: () => setConfirm(null),
    onError: (e, v) => {
      const texts = conflictOf(e)?.needsConfirm;
      setConfirm(texts ? { jobId: v.jobId, texts } : null);
    },
  });
  const conflict = conflictOf(run.error);
  const runError = conflict?.needsConfirm ? null : (conflict?.readOnly ?? (run.error as Error | null)?.message);
  const jobs = (status.data?.jobs ?? []).filter((j) => j.canRun);
  return (
    <div className={dialogStyles.backdrop}>
      <div role="dialog" aria-modal="true" aria-labelledby="run-title" className={dialogStyles.dialog}>
        <h2 id="run-title">Run qbit_manage commands</h2>
        <p className={styles.hint}>Runs use the dry run setting in qbit_manage's config.</p>
        {status.isPending && <p>Loading…</p>}
        {status.error && <p role="alert">{(status.error as Error).message}</p>}
        <ul className={dialogStyles.list}>
          {jobs.map((j) => (
            <li key={j.id}>
              <span>{j.name}</span>
              <button
                type="button"
                className={candStyles.btn}
                aria-label={`Run ${j.name}`}
                disabled={run.isPending}
                onClick={() => run.mutate({ jobId: j.id })}
              >
                Run
              </button>
            </li>
          ))}
        </ul>
        {run.isPending && <p role="status">Running…</p>}
        {run.data && <p role="status">{run.data.message}</p>}
        {runError && <p role="alert">{runError}</p>}
        <div className={dialogStyles.actions}>
          <button type="button" disabled={run.isPending || jobs.length === 0} onClick={() => run.mutate({ jobId: null })}>
            Run enabled commands
          </button>
          <button type="button" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
      {confirm && (
        <ConfirmDialog
          title="Run now?"
          items={confirm.texts.map((t) => ({ key: t, label: t }))}
          warning="Dry run is off in qbit_manage's config: this run really removes torrents or files."
          confirmLabel="Run now"
          defaultAddExclusion={false}
          busy={run.isPending}
          onConfirm={() => run.mutate({ jobId: confirm.jobId, confirmed: confirm.texts })}
          onCancel={() => setConfirm(null)}
        />
      )}
    </div>
  );
}

export default function QbitManageSettings() {
  const queryClient = useQueryClient();
  const config = useQuery({
    queryKey: configKey(TOOL),
    queryFn: () => apiGet<ToolConfigView>(`/tools/${TOOL}/config`),
  });
  const [running, setRunning] = useState(false);

  const acceptYamlWarning = async () => {
    const c = config.data;
    if (!c) throw new Error("Could not load the qbit_manage connection");
    const { url, apiKey, username, password, enabled } = c;
    const saved = await apiSend<ToolConfigView>("PUT", `/tools/${TOOL}/config`, {
      url,
      apiKey,
      username,
      password,
      enabled,
      ackYamlWarning: true,
    });
    queryClient.setQueryData(configKey(TOOL), saved);
  };

  return (
    <>
      <ToolSettingsShell
        toolId={TOOL}
        name="qbit_manage"
        supportedMajor={5}
        actions={
          <button type="button" className={candStyles.btn} onClick={() => setRunning(true)}>
            Run commands
          </button>
        }
        saveWarning={config.data?.yamlWarningAck ? undefined : { text: YAML_WARNING, accept: acceptYamlWarning }}
        render={(ctx) => {
          const groups = isObj(ctx.server.share_limits) ? Object.keys(ctx.server.share_limits) : [];
          return (
            <>
              <p className={styles.hint}>
                Edit categories, trackers and no-hardlinks rules in qbit_manage
                {ctx.toolUrl && (
                  <>
                    {" "}
                    <a href={ctx.toolUrl} target="_blank" rel="noreferrer">
                      Open in qbit_manage
                    </a>
                  </>
                )}
              </p>
              <SettingsSection
                ctx={ctx}
                specs={SPECS}
                path={["commands"]}
                title="Commands"
                description="Commands included in qbit_manage's scheduled runs."
              />
              <SettingsSection ctx={ctx} specs={SPECS} path={["settings"]} title="Settings" />
              {groups.map((g) => (
                <SettingsSection
                  key={g}
                  ctx={ctx}
                  specs={SPECS}
                  path={["share_limits", g]}
                  title={`Share-limit group: ${g}`}
                />
              ))}
              <SettingsSection ctx={ctx} specs={SPECS} path={["recyclebin"]} title="Recycle bin" />
              <SettingsSection ctx={ctx} specs={SPECS} path={["orphaned"]} title="Orphaned files" />
            </>
          );
        }}
      />
      {running && <RunDialog onClose={() => setRunning(false)} />}
    </>
  );
}
