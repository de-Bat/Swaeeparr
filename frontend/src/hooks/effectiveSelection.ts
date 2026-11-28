import { unitLabel, type CandidateUnit, type SeriesGroup } from "../candidates/types";

export interface EffectiveItem {
  key: string;
  label: string;
  sizeBytes: number;
}

export interface EffectiveSelection {
  unitIds: number[];
  wholeSeries: number[];
  items: EffectiveItem[];
  count: number;
  totalBytes: number;
}

/**
 * The single source of truth for what a delete would touch: only units currently present with
 * verdict "remove", and whole series only while their group is present and eligible. Units of a
 * selected whole series fold into that series item.
 */
export function effectiveSelection(
  selectedUnitIds: Set<number>,
  selectedWholeSeries: Set<number>,
  movies: CandidateUnit[],
  groups: SeriesGroup[],
): EffectiveSelection {
  const wholeSeries: number[] = [];
  const items: EffectiveItem[] = [];
  const folded = new Set<number>();
  for (const g of groups) {
    if (selectedWholeSeries.has(g.titleId) && g.wholeSeriesEligible) {
      wholeSeries.push(g.titleId);
      items.push({ key: `s${g.titleId}`, label: `${g.title} (whole series)`, sizeBytes: g.sizeBytes });
      g.units.forEach((u) => folded.add(u.unitId));
    }
  }
  const unitIds: number[] = [];
  const addUnit = (u: CandidateUnit, label: string) => {
    if (u.verdict !== "remove" || !selectedUnitIds.has(u.unitId) || folded.has(u.unitId)) return;
    unitIds.push(u.unitId);
    items.push({ key: `u${u.unitId}`, label, sizeBytes: u.sizeBytes });
  };
  for (const m of movies) addUnit(m, m.year != null ? `${m.title} (${m.year})` : m.title);
  for (const g of groups) for (const u of g.units) addUnit(u, unitLabel(u));
  return {
    unitIds,
    wholeSeries,
    items,
    count: items.length,
    totalBytes: items.reduce((s, i) => s + i.sizeBytes, 0),
  };
}
