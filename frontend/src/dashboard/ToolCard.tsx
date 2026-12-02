import { faGear } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../components/Badge";
import { formatGB } from "../format";
import candStyles from "../candidates/Candidates.module.css";
import styles from "./Dashboard.module.css";
import type { DashboardTool, ToolStat } from "./types";

interface Props {
  tool: DashboardTool;
  busy?: boolean;
  onRun: (toolId: string, jobId?: string) => void;
  onToggleJob: (toolId: string, jobId: string, enabled: boolean) => void;
}

export function formatStat(s: ToolStat): string {
  if (s.format === "bytes") return `${formatGB(Number(s.value))} GB`;
  if (s.format === "number") return Number(s.value).toLocaleString();
  return String(s.value);
}

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "—");

export default function ToolCard({ tool, busy, onRun, onToggleJob }: Props) {
  const [menu, setMenu] = useState(false);
  const status = tool.status;
  const unchecked = !status && !tool.error; // enabled, but no refresh has run yet
  const dot = unchecked ? "grey" : tool.error || !status || !status.reachable ? "red" : "green";
  const dotLabel = { grey: "Not checked yet", red: "Error", green: "Reachable" }[dot];
  const runnable = status?.jobs.filter((j) => j.canRun) ?? [];
  const toggleable = status?.jobs.filter((j) => j.canToggle) ?? [];

  return (
    <section className={styles.card} aria-label={tool.name}>
      <header className={styles.cardHead}>
        <span className={`${styles.dot} ${styles[dot]}`} role="img" aria-label={dotLabel} />
        <h2 className={styles.cardTitle}>{tool.name}</h2>
        {status?.version && <span className={candStyles.muted}>{status.version}</span>}
        <Link
          to={`/settings/tools/${tool.id}`}
          className={styles.gear}
          aria-label={`${tool.name} settings`}
        >
          <FontAwesomeIcon icon={faGear} />
        </Link>
      </header>
      {status?.dryRun && <Badge tone="warn">DRY RUN</Badge>}{" "}
      {status && !status.writable && <Badge>read-only</Badge>}
      {unchecked && <p className={candStyles.muted}>Not checked yet</p>}
      {tool.error && <p role="alert" className={styles.error}>{tool.error}</p>}
      {status?.error && !tool.error && <p role="alert" className={styles.error}>{status.error}</p>}
      {status && !status.supported && <p className={candStyles.muted}>Unsupported version</p>}
      {tool.summary && tool.summary.stats.length > 0 && (
        <dl className={styles.stats}>
          {tool.summary.stats.map((s) => (
            <div key={s.label} className={styles.stat}>
              <dt>{s.label}</dt>
              <dd>{formatStat(s)}</dd>
            </div>
          ))}
        </dl>
      )}
      {status && (
        <p className={candStyles.muted}>
          Last run {when(status.lastRun)} · Next run {when(status.nextRun)}
        </p>
      )}
      {status && (
        <div className={styles.actions}>
          {runnable.length > 1 ? (
            <span className={styles.menuWrap}>
              <button type="button" className={candStyles.btn} disabled={busy} aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>
                Run now ▾
              </button>
              {menu && (
                <div role="menu" className={styles.menu}>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenu(false);
                      onRun(tool.id);
                    }}
                  >
                    All enabled jobs
                  </button>
                  {runnable.map((j) => (
                    <button
                      key={j.id}
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setMenu(false);
                        onRun(tool.id, j.id);
                      }}
                    >
                      {j.name}
                    </button>
                  ))}
                </div>
              )}
            </span>
          ) : (
            <button
              type="button"
              className={candStyles.btn}
              disabled={busy || runnable.length === 0}
              onClick={() => onRun(tool.id, runnable[0]?.id)}
            >
              Run now
            </button>
          )}
          {toggleable.map((j) => (
            <button
              key={j.id}
              type="button"
              className={candStyles.btn}
              disabled={busy || !status.writable}
              onClick={() => onToggleJob(tool.id, j.id, !j.enabled)}
            >
              {j.enabled ? "Pause" : "Resume"} {j.name}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
