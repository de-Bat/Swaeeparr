import { formatGB } from "../format";
import styles from "./SelectionBar.module.css";

interface Props {
  count: number;
  bytes: number;
  onDelete: () => void;
  /** Mobile: stick to the bottom of the viewport. Desktop: footer bar. */
  sticky?: boolean;
  /** Word after the count; "selected" by default. */
  noun?: string;
}

export default function SelectionBar({ count, bytes, onDelete, sticky = false, noun = "selected" }: Props) {
  if (count === 0) return null;
  return (
    <div
      data-testid="selection-bar"
      data-sticky={sticky ? "true" : "false"}
      className={`${styles.bar} ${sticky ? styles.sticky : ""}`}
    >
      <span>{`${count} ${noun} · ${formatGB(bytes)} GB`}</span>
      <button type="button" className={styles.delete} onClick={onDelete}>
        Delete
      </button>
    </div>
  );
}
