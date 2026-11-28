import type { IconDefinition } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import type { ReactNode } from "react";
import styles from "./PageToolbar.module.css";

export interface ToolbarButton {
  icon: IconDefinition;
  label: string;
  onClick: () => void;
  active?: boolean;
}

interface Props {
  buttons: ToolbarButton[];
  right?: ReactNode;
}

export default function PageToolbar({ buttons, right }: Props) {
  return (
    <div className={styles.toolbar} role="toolbar">
      <div className={styles.group}>
        {buttons.map((b) => (
          <button
            key={b.label}
            type="button"
            className={`${styles.button} ${b.active ? styles.active : ""}`}
            aria-pressed={b.active ?? undefined}
            onClick={b.onClick}
          >
            <FontAwesomeIcon icon={b.icon} />
            <span>{b.label}</span>
          </button>
        ))}
      </div>
      {right && <div className={styles.right}>{right}</div>}
    </div>
  );
}
