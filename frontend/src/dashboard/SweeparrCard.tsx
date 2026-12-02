import { Link } from "react-router-dom";
import candStyles from "../candidates/Candidates.module.css";
import { formatGB } from "../format";
import styles from "./Dashboard.module.css";
import type { DashboardData } from "./types";

interface Props {
  data: DashboardData["sweeparr"];
  scanning?: boolean;
  onScan: () => void;
}

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "never");

/** Sweeparr's own card, first in the dashboard's cards grid. */
export default function SweeparrCard({ data, scanning, onScan }: Props) {
  const stats: [string, number, number][] = [
    ["Remove", data.removeCount, data.removeBytes],
    ["Likely", data.likelyCount, data.likelyBytes],
    ["Duplicate groups", data.duplicateGroups, data.duplicatesBytes],
  ];
  return (
    <section className={styles.card} aria-label="Sweeparr">
      <header className={styles.cardHead}>
        <h2 className={styles.cardTitle}>Sweeparr</h2>
      </header>
      <dl className={styles.stats}>
        {stats.map(([label, count, bytes]) => (
          <div key={label} className={styles.stat}>
            <dt>{label}</dt>
            <dd>{`${count.toLocaleString()} · ${formatGB(bytes)} GB`}</dd>
          </div>
        ))}
      </dl>
      <p className={candStyles.muted}>
        Last scan {when(data.lastScan)}
        {data.lastResult && ` · ${data.lastResult}`}
      </p>
      <div className={styles.actions}>
        <button type="button" className={candStyles.btn} disabled={scanning} onClick={onScan}>
          Scan
        </button>
        <Link to="/candidates" className={candStyles.btn}>
          Open
        </Link>
      </div>
    </section>
  );
}
