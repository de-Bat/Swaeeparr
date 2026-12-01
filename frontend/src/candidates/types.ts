export type Confidence = "verified" | "assumed" | "unknown" | "fail";

export interface LocalInfo {
  res: string;
  hdr: boolean | null;
  hebrewSubs: boolean | null;
}

export interface OfferInfo {
  service: string;
  presentation: string | null;
  hdr: boolean | null;
  subtitles: string[];
  url: string | null;
}

export interface Badge {
  service: string;
  presentation: string | null;
  url: string | null;
}

export interface CheckInfo {
  name: string;
  confidence: Confidence;
  reason: string;
}

export interface CandidateUnit {
  unitId: number;
  titleId: number;
  kind: "movie" | "series";
  title: string;
  year: number | null;
  season: number | null;
  posterUrl: string | null;
  sizeBytes: number;
  local: LocalInfo | null;
  offer: OfferInfo | null;
  badges?: Badge[];
  sources?: string[];
  checks: CheckInfo[];
  verdict: string;
  reason: string;
}

export interface SeriesGroup {
  titleId: number;
  title: string;
  year: number | null;
  posterUrl: string | null;
  ended: boolean;
  wholeSeriesEligible: boolean;
  sizeBytes: number;
  units: CandidateUnit[];
}

export interface DeleteOutcome {
  unitId: number | null;
  titleId: number;
  status: "deleted" | "skipped" | "failed";
  message: string;
  freedBytes: number;
  /** Set by POST /duplicates/delete only. */
  copyId?: number | null;
}

export function unitLabel(u: CandidateUnit): string {
  return u.season == null ? u.title : `${u.title} season ${u.season}`;
}
