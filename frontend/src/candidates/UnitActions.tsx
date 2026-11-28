import { useState } from "react";
import styles from "./Candidates.module.css";
import { unitLabel, type CandidateUnit } from "./types";

interface Props {
  unit: CandidateUnit;
  selected: boolean;
  onToggle: () => void;
  onConfirm: () => void;
  onNeverSuggest: () => void;
}

/** Checkbox for REMOVE rows; Confirm / Never suggest for LIKELY rows. */
export default function UnitActions({ unit, selected, onToggle, onConfirm, onNeverSuggest }: Props) {
  const [checking, setChecking] = useState(false);
  const label = unitLabel(unit);

  if (unit.verdict === "remove") {
    return (
      <label className={styles.checkbox} onClick={(e) => e.stopPropagation()}>
        <input type="checkbox" aria-label={`Select ${label}`} checked={selected} onChange={onToggle} />
      </label>
    );
  }
  if (unit.verdict !== "likely_remove") return null;
  return (
    <div className={styles.actions} onClick={(e) => e.stopPropagation()}>
      <button type="button" className={styles.btn} aria-expanded={checking} onClick={() => setChecking(!checking)}>
        Confirm
      </button>
      <button type="button" className={styles.btn} onClick={onNeverSuggest}>
        Never suggest
      </button>
      {checking && (
        <div className={styles.checkPanel}>
          {unit.offer?.url && (
            <a className={styles.btn} href={unit.offer.url} target="_blank" rel="noopener noreferrer">
              Check on {unit.offer.service}
            </a>
          )}
          <button type="button" className={`${styles.btn} ${styles.primary}`} onClick={onConfirm}>
            I checked — confirm
          </button>
        </div>
      )}
    </div>
  );
}
