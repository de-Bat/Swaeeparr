import { faRotate } from "@fortawesome/free-solid-svg-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "../api";
import candStyles from "../candidates/Candidates.module.css";
import { Badge } from "../components/Badge";
import StreamBadges from "../components/StreamBadges";
import ToastList, { useToasts } from "../components/Toasts";
import styles from "../dashboard/Dashboard.module.css";
import ToolCard from "../dashboard/ToolCard";
import type { DashboardData } from "../dashboard/types";
import { formatGB } from "../format";
import { useIsMobile } from "../hooks/useIsMobile";
import PageToolbar from "../layout/PageToolbar";

const SOURCE_LABEL: Record<string, string> = { streaming: "Streaming", duplicates: "Duplicate", subtitles: "Subtitles" };
const sourceLabel = (s: string) => SOURCE_LABEL[s] ?? s;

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
  const run = useMutation({
    mutationFn: (v: { toolId: string; jobId?: string }) =>
      apiSend<{ message: string }>("POST", `/tools/${v.toolId}/run`, v.jobId ? { jobId: v.jobId } : {}),
    onSuccess: (r, v) => {
      push("success", `${v.toolId}: ${r.message}`);
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e: Error, v) => push("error", `${v.toolId}: run failed: ${e.message}`),
  });
  const toggle = useMutation({
    mutationFn: (v: { toolId: string; jobId: string; enabled: boolean }) =>
      apiSend("POST", `/tools/${v.toolId}/jobs/${v.jobId}`, { enabled: v.enabled }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["dashboard"] }),
    onError: (e: Error, v) => push("error", `${v.toolId}: ${e.message}`),
  });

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
            {d.tools.length > 0 && (
              <>
                <h2 className={styles.heading}>Tools</h2>
                <div className={styles.cards}>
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
              </>
            )}
            <h2 className={styles.heading}>Reclaimable items</h2>
            {d.items.length === 0 ? (
              <p>Nothing to reclaim right now.</p>
            ) : (
              mobile ? (
                <ul className={styles.stack}>
                  {d.items.map((r) => (
                    <li key={r.titleId} className={styles.stackRow}>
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
                    <tr key={r.titleId}>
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
      <ToastList toasts={toasts} onDismiss={dismiss} />
    </div>
  );
}
