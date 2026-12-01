import { useState } from "react";
import { formatGB } from "../format";
import styles from "./ConfirmDialog.module.css";

export interface DialogItem {
  key: string;
  label: string;
  /** Omit for non-file items; sizes and the total show only when items carry bytes. */
  bytes?: number;
}

interface Props {
  items: DialogItem[];
  defaultAddExclusion: boolean;
  busy?: boolean;
  /** Replaces the default Radarr/Sonarr warning; also drops the import-exclusion option. */
  warning?: string;
  /** Replaces "Delete N items?". */
  title?: string;
  /** Replaces "Delete" on the confirm button. */
  confirmLabel?: string;
  onConfirm: (addExclusion: boolean) => void;
  onCancel: () => void;
}

export default function ConfirmDialog({
  items,
  defaultAddExclusion,
  busy,
  warning,
  title,
  confirmLabel,
  onConfirm,
  onCancel,
}: Props) {
  const [addExclusion, setAddExclusion] = useState(defaultAddExclusion);
  const sized = items.some((i) => i.bytes !== undefined);
  const total = items.reduce((s, i) => s + (i.bytes ?? 0), 0);
  return (
    <div className={styles.backdrop}>
      <div role="dialog" aria-modal="true" aria-labelledby="confirm-title" className={styles.dialog}>
        <h2 id="confirm-title">
          {title ?? `Delete ${items.length} ${items.length === 1 ? "item" : "items"}?`}
        </h2>
        {items.length > 0 && (
          <ul className={styles.list}>
            {items.map((i) => (
              <li key={i.key}>
                <span>{i.label}</span>
                {i.bytes !== undefined && <span className={styles.size}>{formatGB(i.bytes)} GB</span>}
              </li>
            ))}
          </ul>
        )}
        {sized && <p className={styles.total}>Total: {formatGB(total)} GB</p>}
        <p>{warning ?? "Files will be deleted through Radarr/Sonarr. This cannot be undone."}</p>
        {warning === undefined && (
        <label className={styles.check}>
          <input type="checkbox" checked={addExclusion} onChange={(e) => setAddExclusion(e.target.checked)} />
          Add to import exclusions
        </label>
        )}
        <div className={styles.actions}>
          <button type="button" className={styles.cancel} onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className={styles.danger} disabled={busy} onClick={() => onConfirm(addExclusion)}>
            {confirmLabel ?? "Delete"}
          </button>
        </div>
      </div>
    </div>
  );
}
