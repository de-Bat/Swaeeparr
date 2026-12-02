import { faRotate } from "@fortawesome/free-solid-svg-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { apiGet, apiSend, conflictOf } from "../api";
import candStyles from "../candidates/Candidates.module.css";
import { Badge } from "../components/Badge";
import ConfirmDialog from "../components/ConfirmDialog";
import StreamBadges from "../components/StreamBadges";
import ToastList, { useToasts } from "../components/Toasts";
import styles from "../dashboard/Dashboard.module.css";
import SweeparrCard from "../dashboard/SweeparrCard";
import ToolCard from "../dashboard/ToolCard";
import type { DashboardData } from "../dashboard/types";
import { formatGB } from "../format";
import { useIsMobile } from "../hooks/useIsMobile";
import PageToolbar from "../layout/PageToolbar";

const SOURCE_LABEL: Record<string, string> = { streaming: "Streaming", duplicates: "Duplicate", subtitles: "Subtitles" };
const sourceLabel = (s: string) => SOURCE_LABEL[s] ?? s;
const rowKey = (r: { titleId: number; season: number | null }) => `${r.titleId}-${r.season ?? "m"}`;

type RunVars = { toolId: string; jobId?: string; confirmed?: string[] };
type ToggleVars = { toolId: string; jobId: string; enabled: boolean; confirmed?: string[] };
/** A run/toggle the tool answered with needsConfirm: resent with the texts once confirmed. */
type Pending = { texts: string[] } & ({ kind: "run"; vars: RunVars } | { kind: "toggle"; vars: ToggleVars });

export default function Dashboard() {
  const mobile = useIsMobile();
  const queryClient = useQueryClient();
  const { toasts, push, dismiss } = useToasts();
  const dash = useQuery({ queryKey: ["dashboard"], queryFn: () => apiGet<DashboardData>("/dashboard") });

  const refresh = useMutation({
    mutationFn: () => apiSend<DashboardData>("POST", "/dashboard/refresh"),
    onSuccess: (d) => queryClient.setQueryData(["dashboard"], d),
    onError: (e: Error) => push("error", `Refresh failed: ${e.message}`),
  });
  const scan = useMutation({
    mutationFn: () => apiSend("POST", "/system/tasks/scan"),
    onSuccess: () => {
      push("success", "Scan started");
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e: Error) => push("error", `Scan failed: ${e.message}`),
  });
  const [pending, setPending] = useState<Pending | null>(null);
  const actionError = (e: Error, toolId: string, what: string, ask: (texts: string[]) => Pending) => {
    const c = conflictOf(e);
    if (c?.needsConfirm) setPending(ask(c.needsConfirm));
    else push("error", `${toolId}: ${what}${c?.readOnly ?? e.message}`);
  };
  const run = useMutation({
    mutationFn: (v: RunVars) =>
      apiSend<{ message: string }>("POST", `/tools/${v.toolId}/run`, {
        ...(v.jobId ? { jobId: v.jobId } : {}),
        ...(v.confirmed ? { confirmed: v.confirmed } : {}),
      }),
    onSuccess: (r, v) => {
      setPending(null);
      push("success", `${v.toolId}: ${r.message}`);
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e: Error, v) => actionError(e, v.toolId, "run failed: ", (texts) => ({ kind: "run", vars: v, texts })),
  });
  const toggle = useMutation({
    mutationFn: (v: ToggleVars) =>
      apiSend("POST", `/tools/${v.toolId}/jobs/${v.jobId}`, {
        enabled: v.enabled,
        ...(v.confirmed ? { confirmed: v.confirmed } : {}),
      }),
    onSuccess: () => {
      setPending(null);
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e: Error, v) => actionError(e, v.toolId, "", (texts) => ({ kind: "toggle", vars: v, texts })),
  });
  const confirmPending = () => {
    if (!pending) return;
    if (pending.kind === "run") run.mutate({ ...pending.vars, confirmed: pending.texts });
    else toggle.mutate({ ...pending.vars, confirmed: pending.texts });
  };

  const d = dash.data;
  const tiles: [string, number][] = d
    ? [
        ["Reclaimable", d.totals.reclaimableBytes],
        ["Likely", d.totals.likelyBytes],
        ["Duplicates", d.totals.duplicatesBytes],
        ["Freed (30d)", d.totals.freed30dBytes],
      ]
    : [];

  return (
    <div className={candStyles.page} data-testid="dashboard-page">
      <PageToolbar
        buttons={[
          { icon: faRotate, label: refresh.isPending ? "Refreshing…" : "Refresh", onClick: () => refresh.mutate() },
        ]}
        right={
          <button type="button" className={candStyles.btn} disabled={scan.isPending} onClick={() => scan.mutate()}>
            Scan now
          </button>
        }
      />
      <div className={candStyles.content}>
        {dash.error && <p role="alert">Could not load dashboard: {(dash.error as Error).message}</p>}
        {dash.isPending && <p>Loading…</p>}
        {d && (
          <>
            <div className={styles.totals}>
              {tiles.map(([label, bytes]) => (
                <div key={label} className={styles.tile}>
                  <div className={styles.tileLabel}>{label}</div>
                  <div className={styles.tileValue}>{formatGB(bytes)} GB</div>
                </div>
              ))}
            </div>
            <div className={styles.cards}>
              <SweeparrCard data={d.sweeparr} scanning={scan.isPending} onScan={() => scan.mutate()} />
              {d.tools.map((t) => (
                <ToolCard
                  key={t.id}
                  tool={t}
                  busy={run.isPending || toggle.isPending}
                  onRun={(toolId, jobId) => run.mutate({ toolId, jobId })}
                  onToggleJob={(toolId, jobId, enabled) => toggle.mutate({ toolId, jobId, enabled })}
                />
              ))}
            </div>
            <h2 className={styles.heading}>Reclaimable items</h2>
            {d.items.length === 0 ? (
              <p>Nothing to reclaim right now.</p>
            ) : (
              mobile ? (
                <ul className={styles.stack}>
                  {d.items.map((r) => (
                    <li key={rowKey(r)} className={styles.stackRow}>
                      <div>
                        <span className={candStyles.titleText}>{r.title}</span>
                        {r.year != null && <span className={candStyles.muted}> ({r.year})</span>}
                        {r.season != null && <span className={candStyles.muted}> Season {r.season}</span>}
                        <span className={styles.stackSize}>{formatGB(r.sizeBytes)} GB</span>
                      </div>
                      <span className={styles.sources}>
                        {r.sources.map((s) => (
                          <Badge key={s}>{sourceLabel(s)}</Badge>
                        ))}
                        <StreamBadges badges={r.badges} />
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
              <table className={candStyles.table}>
                <thead>
                  <tr>
                    <th scope="col">Title</th>
                    <th scope="col">Source</th>
                    <th scope="col">Streaming</th>
                    <th scope="col" className={candStyles.num}>Size</th>
                  </tr>
                </thead>
                <tbody>
                  {d.items.map((r) => (
                    <tr key={rowKey(r)}>
                      <td>
                        <span className={candStyles.titleText}>{r.title}</span>
                        {r.year != null && <span className={candStyles.muted}> ({r.year})</span>}
                        {r.season != null && <span className={candStyles.muted}> Season {r.season}</span>}
                      </td>
                      <td>
                        <span className={styles.sources}>
                          {r.sources.map((s) => (
                            <Badge key={s}>{sourceLabel(s)}</Badge>
                          ))}
                        </span>
                      </td>
                      <td>
                        <StreamBadges badges={r.badges} />
                      </td>
                      <td className={candStyles.num}>{formatGB(r.sizeBytes)} GB</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              )
            )}
          </>
        )}
      </div>
      {pending && (
        <ConfirmDialog
          title={pending.kind === "run" ? "Run now?" : "Turn on job?"}
          items={pending.texts.map((t) => ({ key: t, label: t }))}
          warning={`This makes ${pending.vars.toolId} really remove downloads or files.`}
          confirmLabel={pending.kind === "run" ? "Run now" : "Turn on"}
          defaultAddExclusion={false}
          busy={run.isPending || toggle.isPending}
          onConfirm={confirmPending}
          onCancel={() => setPending(null)}
        />
      )}
      <ToastList toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
