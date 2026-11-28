import { useState } from "react";
import { formatGB } from "../format";
import styles from "./ConfirmDialog.module.css";

export interface DialogItem {
  key: string;
  label: string;
  bytes: number;
}

interface Props {
  items: DialogItem[];
  defaultAddExclusion: boolean;
  busy?: boolean;
  onConfirm: (addExclusion: boolean) => void;
  onCancel: () => void;
}

export default function ConfirmDialog({ items, defaultAddExclusion, busy, onConfirm, onCancel }: Props) {
  const [addExclusion, setAddExclusion] = useState(defaultAddExclusion);
  const total = items.reduce((s, i) => s + i.bytes, 0);
  return (
    <div className={styles.backdrop}>
      <div role="dialog" aria-modal="true" aria-labelledby="confirm-title" className={styles.dialog}>
        <h2 id="confirm-title">
          Delete {items.length} {items.length === 1 ? "item" : "items"}?
        </h2>
        <ul className={styles.list}>
          {items.map((i) => (
            <li key={i.key}>
              <span>{i.label}</span>
              <span className={styles.size}>{formatGB(i.bytes)} GB</span>
            </li>
          ))}
        </ul>
        <p className={styles.total}>Total: {formatGB(total)} GB</p>
        <p>Files will be deleted through Radarr/Sonarr. This cannot be undone.</p>
        <label className={styles.check}>
          <input type="checkbox" checked={addExclusion} onChange={(e) => setAddExclusion(e.target.checked)} />
          Add to import exclusions
        </label>
        <div className={styles.actions}>
          <button type="button" className={styles.cancel} onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className={styles.danger} disabled={busy} onClick={() => onConfirm(addExclusion)}>
            Delete
          </button>
        </div>
      </div>
    </div>
  );
}
