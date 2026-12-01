import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { apiGet, apiSend } from "../api";
import { Badge, QualityBadge } from "../components/Badge";
import ConfirmDialog from "../components/ConfirmDialog";
import PosterCard from "../components/PosterCard";
import SelectionBar from "../components/SelectionBar";
import StreamBadges from "../components/StreamBadges";
import ToastList, { useToasts } from "../components/Toasts";
import { formatGB } from "../format";
import { useIsMobile } from "../hooks/useIsMobile";
import { useSelection } from "../hooks/useSelection";
import styles from "./Candidates.module.css";
import dupStyles from "./Duplicates.module.css";
import type { Badge as StreamBadge, DeleteOutcome } from "./types";

interface DupCopy {
  copyId: number;
  path: string;
  res: string;
  hdr: boolean | null;
  hebrewSubs: boolean | null;
  sizeBytes: number;
  tracked: boolean;
  keep: boolean;
  deletable: boolean;
  reason: string | null;
}

interface DupGroup {
  titleId: number;
  title: string;
  year: number | null;
  posterUrl: string | null;
  status: "ok" | "import_first" | "no_tracked";
  reclaimableBytes: number;
  badges: StreamBadge[];
  copies: DupCopy[];
}

const STATUS_TEXT: Partial<Record<DupGroup["status"], string>> = {
  import_first: "Better copy isn't managed by Radarr — import it in Radarr (Manual Import), then rescan",
  no_tracked: "Can't tell which copy Radarr manages — nothing can be deleted",
};

const basename = (path: string) => path.split(/[\\/]/).pop() ?? path;

interface RowProps {
  group: DupGroup;
  selected: Set<number>;
  onToggle: (id: number) => void;
  onKeep: (group: DupGroup, copyId: number) => void;
}

function CopyControls({ group, c, selected, onToggle, onKeep }: RowProps & { c: DupCopy }) {
  return (
    <div className={dupStyles.controls}>
      <label className={styles.checkbox}>
        <input
          type="radio"
          name={`keep-${group.titleId}`}
          aria-label={`Keep this one: ${basename(c.path)}`}
          checked={c.keep}
          onChange={() => onKeep(group, c.copyId)}
        />
        <span className={styles.muted}>Keep this one</span>
      </label>
      {c.deletable && (
        <label className={styles.checkbox}>
          <input
            type="checkbox"
            aria-label={`Select ${basename(c.path)}`}
            checked={selected.has(c.copyId)}
            onChange={() => onToggle(c.copyId)}
          />
        </label>
      )}
    </div>
  );
}

function CopyInfo({ c }: { c: DupCopy }) {
  return (
    <>
      <div className={styles.badges}>
        <QualityBadge res={c.res} hdr={c.hdr} />
        {c.hebrewSubs && (
          <Badge>
            <span lang="he">עב</span>
          </Badge>
        )}
        <Badge tone={c.tracked ? "accent" : "neutral"}>{c.tracked ? "Radarr" : "Extra"}</Badge>
      </div>
      <div className={dupStyles.path}>{c.path}</div>
      {!c.deletable && c.reason && <div className={styles.reason}>{c.reason}</div>}
    </>
  );
}

function GroupHead({ group, showTitle }: { group: DupGroup; showTitle: boolean }) {
  const text = STATUS_TEXT[group.status];
  return (
    <div className={styles.details}>
      <div className={styles.badges}>
        {showTitle && <span className={styles.titleText}>{group.title}</span>}
        {showTitle && group.year != null && <span className={styles.muted}>{group.year}</span>}
        <StreamBadges badges={group.badges} />
        <span className={styles.muted}>{formatGB(group.reclaimableBytes)} GB reclaimable</span>
      </div>
      {text && <div className={dupStyles.status}>{text}</div>}
    </div>
  );
}

function GroupTable(p: RowProps) {
  const { group } = p;
  return (
    <section className={dupStyles.group}>
      <GroupHead group={group} showTitle />
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Copy</th>
            <th scope="col" className={styles.num}>
              Size
            </th>
            <th scope="col">Keep / select</th>
          </tr>
        </thead>
        <tbody>
          {group.copies.map((c) => (
            <tr key={c.copyId} className={p.selected.has(c.copyId) ? styles.rowSelected : undefined}>
              <td>
                <CopyInfo c={c} />
              </td>
              <td className={styles.num}>{formatGB(c.sizeBytes)} GB</td>
              <td>
                <CopyControls {...p} c={c} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function GroupCard(p: RowProps) {
  const { group } = p;
  return (
    <PosterCard title={group.title} year={group.year} posterUrl={group.posterUrl} variant="card">
      <GroupHead group={group} showTitle={false} />
      {group.copies.map((c) => (
        <div key={c.copyId} className={`${styles.season} ${p.selected.has(c.copyId) ? styles.rowSelected : ""}`}>
          <div className={styles.seasonHead}>
            <span className={styles.muted}>{formatGB(c.sizeBytes)} GB</span>
            <CopyControls {...p} c={c} />
          </div>
          <CopyInfo c={c} />
        </div>
      ))}
    </PosterCard>
  );
}

export default function Duplicates() {
  const mobile = useIsMobile();
  const queryClient = useQueryClient();
  const { toasts, push, dismiss } = useToasts();
  const selection = useSelection();
  const [dialogOpen, setDialogOpen] = useState(false);

  const groupsQuery = useQuery({
    queryKey: ["duplicates"],
    queryFn: () => apiGet<DupGroup[]>("/duplicates"),
  });
  const groups = useMemo(() => groupsQuery.data ?? [], [groupsQuery.data]);

  const selectedCopies = useMemo(
    () =>
      groups.flatMap((g) =>
        g.copies.filter((c) => c.deletable && selection.selected.has(c.copyId)).map((c) => ({ g, c })),
      ),
    [groups, selection.selected],
  );
  const totalBytes = selectedCopies.reduce((s, { c }) => s + c.sizeBytes, 0);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["duplicates"] });

  const keepMut = useMutation({
    mutationFn: ({ group, copyId }: { group: DupGroup; copyId: number }) =>
      apiSend("POST", `/duplicates/${group.titleId}/keep`, { copyId }),
    onSuccess: () => {
      // The kept copy changes what is reclaimable and deletable; drop stale picks.
      selection.clear();
      return refresh();
    },
    onError: (e: Error) => push("error", `Keep failed: ${e.message}`),
  });

  const deleteMut = useMutation({
    mutationFn: () =>
      apiSend<DeleteOutcome[]>("POST", "/duplicates/delete", { copyIds: selectedCopies.map(({ c }) => c.copyId) }),
    onSuccess: (outcomes) => {
      for (const o of outcomes) {
        const name =
          selectedCopies
            .filter(({ g }) => g.titleId === o.titleId)
            .map(({ c }) => basename(c.path))
            .join(", ") || `title ${o.titleId}`;
        if (o.status === "deleted") push("success", `Deleted ${name} — freed ${formatGB(o.freedBytes)} GB`);
        else
          push(
            o.status === "skipped" ? "warn" : "error",
            `${o.status === "skipped" ? "Skipped" : "Failed"} ${name}: ${o.message}`,
          );
      }
      setDialogOpen(false);
      selection.clear();
      void refresh();
    },
    onError: (e: Error) => {
      setDialogOpen(false);
      push("error", `Delete failed: ${e.message}`);
    },
  });

  const rowProps = (group: DupGroup): RowProps => ({
    group,
    selected: selection.selected,
    onToggle: selection.toggle,
    onKeep: (g, copyId) => keepMut.mutate({ group: g, copyId }),
  });

  return (
    <>
      {groupsQuery.error && <p role="alert">Could not load duplicates: {(groupsQuery.error as Error).message}</p>}
      {groupsQuery.isPending && <p>Loading…</p>}
      {groupsQuery.data && groups.length === 0 && <p>No duplicate copies found.</p>}
      <div className={mobile ? styles.cardList : dupStyles.list}>
        {groups.map((g) =>
          mobile ? <GroupCard key={g.titleId} {...rowProps(g)} /> : <GroupTable key={g.titleId} {...rowProps(g)} />,
        )}
      </div>
      <SelectionBar
        count={selectedCopies.length}
        bytes={totalBytes}
        noun="copies"
        sticky={mobile}
        onDelete={() => setDialogOpen(true)}
      />
      {dialogOpen && (
        <ConfirmDialog
          items={selectedCopies.map(({ c }) => ({
            key: String(c.copyId),
            label: basename(c.path),
            bytes: c.sizeBytes,
          }))}
          defaultAddExclusion={false}
          warning="Files are deleted from disk by Sweeparr. This cannot be undone."
          busy={deleteMut.isPending}
          onConfirm={() => deleteMut.mutate()}
          onCancel={() => setDialogOpen(false)}
        />
      )}
      <ToastList toasts={toasts} onDismiss={dismiss} />
    </>
  );
}
