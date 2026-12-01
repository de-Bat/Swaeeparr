import { streamLabel } from "./Badge";
import type { Badge as BadgeInfo } from "../candidates/types";
import styles from "./StreamBadges.module.css";

/** Informational streaming-service chips; a chip links out when the offer has a url. */
export default function StreamBadges({ badges }: { badges: BadgeInfo[] }) {
  if (badges.length === 0) return null;
  return (
    <span className={styles.row}>
      {badges.map((b) => {
        const label = streamLabel(b.presentation);
        const text = label ? `${b.service} ${label}` : b.service;
        return b.url ? (
          <a key={b.service} className={styles.chip} href={b.url} target="_blank" rel="noreferrer">
            {text}
          </a>
        ) : (
          <span key={b.service} className={styles.chip}>
            {text}
          </span>
        );
      })}
    </span>
  );
}
