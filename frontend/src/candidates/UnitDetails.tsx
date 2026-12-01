import { Badge, ConfidenceIcon, QualityBadge, VerdictPill, streamLabel } from "../components/Badge";
import StreamBadges from "../components/StreamBadges";
import styles from "./Candidates.module.css";
import type { CandidateUnit } from "./types";

/** Quality / offer badges, verdict pill and reason for one unit. */
export default function UnitDetails({ unit, showVerdict = true }: { unit: CandidateUnit; showVerdict?: boolean }) {
  const subs = unit.checks.find((c) => c.name === "subtitles");
  const stream = streamLabel(unit.offer?.presentation ?? null);
  return (
    <div className={styles.details}>
      <div className={styles.badges}>
        {unit.local && <QualityBadge res={unit.local.res} hdr={unit.local.hdr} />}
        {unit.offer && (
          <Badge tone="accent">{stream ? `${unit.offer.service} · ${stream}` : unit.offer.service}</Badge>
        )}
        {subs && (
          <Badge>
            <span lang="he">עב</span>
            <ConfidenceIcon confidence={subs.confidence} />
          </Badge>
        )}
        {unit.badges && <StreamBadges badges={unit.badges} />}
        {showVerdict && <VerdictPill verdict={unit.verdict} />}
      </div>
      <div className={styles.reason}>{unit.reason}</div>
      {subs?.reason && !unit.reason.includes(subs.reason) && (
        <div className={styles.reason}>{subs.reason}</div>
      )}
    </div>
  );
}
