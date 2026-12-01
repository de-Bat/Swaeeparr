import type { Badge } from "../candidates/types";

export interface ToolJob {
  id: string;
  name: string;
  enabled: boolean | null;
  canToggle: boolean;
  canRun: boolean;
}

export interface ToolStatus {
  reachable: boolean;
  version: string | null;
  supported: boolean;
  writable: boolean;
  dryRun: boolean | null;
  running: boolean | null;
  lastRun: string | null;
  nextRun: string | null;
  lastResult: string | null;
  jobs: ToolJob[];
  error: string | null;
}

export interface ToolStat {
  label: string;
  value: number | string;
  format: "number" | "bytes" | "text";
}

export interface DashboardTool {
  id: string;
  name: string;
  at: string | null;
  status: ToolStatus | null;
  summary: { stats: ToolStat[] } | null;
  error: string | null;
}

export interface DashboardItem {
  titleId: number;
  kind: "movie" | "series";
  title: string;
  year: number | null;
  season: number | null;
  sizeBytes: number;
  badges: Badge[];
  verdict: string | null;
  sources: string[];
}

export interface DashboardData {
  totals: { reclaimableBytes: number; likelyBytes: number; duplicatesBytes: number; freed30dBytes: number };
  sweeparr: {
    removeCount: number;
    removeBytes: number;
    likelyCount: number;
    likelyBytes: number;
    duplicateGroups: number;
    duplicatesBytes: number;
    lastScan: string | null;
    lastResult: string | null;
  };
  items: DashboardItem[];
  tools: DashboardTool[];
}
