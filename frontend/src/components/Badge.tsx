import {
  faCircleCheck,
  faCircleQuestion,
  faCircleXmark,
  faTriangleExclamation,
} from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import type { ReactNode } from "react";
import type { Confidence } from "../candidates/types";
import styles from "./Badge.module.css";

type Tone = "neutral" | "accent" | "warn" | "danger";

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`${styles.badge} ${styles[tone]}`}>{children}</span>;
}

const RES_LABEL: Record<string, string> = { SD: "SD", HD: "1080p", UHD: "4K" };
const STREAM_LABEL: Record<string, string> = { SD: "SD", HD: "HD", UHD: "4K" };

export function QualityBadge({ res, hdr }: { res: string; hdr: boolean | null }) {
  const label = RES_LABEL[res] ?? res;
  return <Badge>{hdr ? `${label} HDR` : label}</Badge>;
}

export function streamLabel(presentation: string | null): string | null {
  return presentation ? (STREAM_LABEL[presentation] ?? presentation) : null;
}

const ICONS = {
  verified: { icon: faCircleCheck, cls: "verified" },
  assumed: { icon: faTriangleExclamation, cls: "assumed" },
  unknown: { icon: faCircleQuestion, cls: "unknown" },
  fail: { icon: faCircleXmark, cls: "fail" },
} as const;

export function ConfidenceIcon({ confidence }: { confidence: Confidence }) {
  const { icon, cls } = ICONS[confidence];
  return (
    <span role="img" aria-label={confidence} className={`${styles.confidence} ${styles[cls]}`}>
      <FontAwesomeIcon icon={icon} aria-hidden="true" />
    </span>
  );
}

export function VerdictPill({ verdict }: { verdict: string }) {
  if (verdict === "remove") return <Badge tone="danger">Remove</Badge>;
  if (verdict === "likely_remove") return <Badge tone="warn">Likely remove</Badge>;
  return <Badge>Keep</Badge>;
}
