import { faCircleCheck, faCircleXmark, faSpinner } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "../api";
import candStyles from "../candidates/Candidates.module.css";
import PageToolbar from "../layout/PageToolbar";
import styles from "./Pages.module.css";

interface Task {
  name: string;
  lastRun: string | null;
  lastResult: string | null;
  nextRun: string | null;
  running: boolean;
}

const POLL_MS = 3000;
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "—");

export function SystemTasks() {
  const queryClient = useQueryClient();
  const tasks = useQuery({
    queryKey: ["system", "tasks"],
    queryFn: () => apiGet<Task[]>("/system/tasks"),
    // Poll only while something is running.
    refetchInterval: (query) => (query.state.data?.some((t) => t.running) ? POLL_MS : false),
  });
  const scan = useMutation({
    mutationFn: () => apiSend("POST", "/system/tasks/scan"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["system", "tasks"] }),
  });
  const rows = tasks.data ?? [];
  const anyRunning = rows.some((t) => t.running);

  return (
    <div className={candStyles.page}>
      <PageToolbar
        buttons={[]}
        right={
          <button
            type="button"
            className={`${candStyles.btn} ${candStyles.primary}`}
            disabled={anyRunning || scan.isPending}
            onClick={() => scan.mutate()}
          >
            Scan now
          </button>
        }
      />
      <div className={candStyles.content}>
        {tasks.error && <p role="alert">Could not load tasks: {(tasks.error as Error).message}</p>}
        {scan.error && <p role="alert">Could not start scan: {(scan.error as Error).message}</p>}
        {tasks.isPending && <p>Loading…</p>}
        {rows.length > 0 && (
          <div className={styles.scroll}>
            <table className={candStyles.table}>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Last run</th>
                  <th scope="col">Last result</th>
                  <th scope="col">Next run</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((t) => (
                  <tr key={t.name}>
                    <td>
                      <span className={candStyles.titleText}>{t.name}</span>{" "}
                      {t.running && (
                        <span role="status" aria-label="Running" className={styles.spinner}>
                          <FontAwesomeIcon icon={faSpinner} spin aria-hidden="true" />
                        </span>
                      )}
                    </td>
                    <td>{when(t.lastRun)}</td>
                    <td>{t.lastResult ?? "—"}</td>
                    <td>{when(t.nextRun)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

const CONNECTIONS = [
  ["jellyfin", "Jellyfin"],
  ["radarr", "Radarr"],
  ["sonarr", "Sonarr"],
  ["tmdb", "TMDB"],
  ["jellyseerr", "Jellyseerr"],
  ["bazarr", "Bazarr"],
] as const;

interface TestResult {
  ok: boolean;
  message: string;
}

export function SystemStatus() {
  const status = useQuery({
    queryKey: ["system", "status"],
    queryFn: () => apiGet<{ appName: string; version: string }>("/system/status"),
  });
  const tests = useQueries({
    queries: CONNECTIONS.map(([name]) => ({
      queryKey: ["system", "connection-test", name],
      queryFn: () => apiSend<TestResult>("POST", `/settings/connections/${name}/test`),
      staleTime: 0,
      refetchOnWindowFocus: false,
    })),
  });

  return (
    <div className={candStyles.page}>
      <PageToolbar buttons={[]} />
      <div className={candStyles.content}>
        <p>
          Version <strong>{status.data?.version ?? "…"}</strong>
        </p>
        <h2>Connections</h2>
        <ul className={styles.statusList}>
          {CONNECTIONS.map(([name, label], i) => {
            const t = tests[i];
            const result = t.data;
            const notConfigured = result && !result.ok && result.message === "Not configured";
            return (
              <li key={name}>
                <span className={styles.connName}>{label}</span>
                {t.isPending && <span className={candStyles.muted}>Checking…</span>}
                {t.error && (
                  <>
                    <span role="img" aria-label={`${label} failed`} className={styles.fail}>
                      <FontAwesomeIcon icon={faCircleXmark} aria-hidden="true" />
                    </span>
                    <span>{(t.error as Error).message}</span>
                  </>
                )}
                {notConfigured && <span className={candStyles.muted}>not configured</span>}
                {result && !notConfigured && (
                  <>
                    <span
                      role="img"
                      aria-label={`${label} ${result.ok ? "ok" : "failed"}`}
                      className={result.ok ? styles.ok : styles.fail}
                    >
                      <FontAwesomeIcon icon={result.ok ? faCircleCheck : faCircleXmark} aria-hidden="true" />
                    </span>
                    <span>{result.message}</span>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
