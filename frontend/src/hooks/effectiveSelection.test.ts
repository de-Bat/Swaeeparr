import { describe, expect, it } from "vitest";
import type { CandidateUnit, SeriesGroup } from "../candidates/types";
import { effectiveSelection } from "./effectiveSelection";

function unit(over: Partial<CandidateUnit>): CandidateUnit {
  return {
    unitId: 1,
    titleId: 10,
    kind: "movie",
    title: "Alpha",
    year: 2020,
    season: null,
    posterUrl: null,
    sizeBytes: 1e9,
    local: null,
    offer: null,
    checks: [],
    verdict: "remove",
    reason: "",
    ...over,
  };
}

function group(over: Partial<SeriesGroup>): SeriesGroup {
  const units = [
    unit({ unitId: 31, titleId: 20, kind: "series", title: "Show", season: 1, sizeBytes: 1e9 }),
    unit({ unitId: 32, titleId: 20, kind: "series", title: "Show", season: 2, sizeBytes: 2e9 }),
  ];
  return {
    titleId: 20,
    title: "Show",
    year: 2015,
    posterUrl: null,
    ended: true,
    wholeSeriesEligible: true,
    sizeBytes: 3e9,
    units,
    ...over,
  };
}

describe("effectiveSelection", () => {
  it("drops unit whose verdict changed to likely_remove", () => {
    const r = effectiveSelection(new Set([1, 2]), new Set(), [unit({}), unit({ unitId: 2, verdict: "likely_remove" })], []);
    expect(r.unitIds).toEqual([1]);
    expect(r.count).toBe(1);
  });

  it("drops whole series whose group disappeared", () => {
    const r = effectiveSelection(new Set([31, 32]), new Set([20]), [], []);
    expect(r.wholeSeries).toEqual([]);
    expect(r.unitIds).toEqual([]);
    expect(r.count).toBe(0);
  });

  it("drops whole series that is no longer eligible, keeping its remove seasons as units", () => {
    const g = group({ wholeSeriesEligible: false });
    const r = effectiveSelection(new Set([31]), new Set([20]), [], [g]);
    expect(r.wholeSeries).toEqual([]);
    expect(r.unitIds).toEqual([31]);
  });

  it("whole series counts as one item with group size", () => {
    const r = effectiveSelection(new Set([31, 32]), new Set([20]), [unit({})], [group({})]);
    expect(r.wholeSeries).toEqual([20]);
    expect(r.unitIds).toEqual([]);
    expect(r.count).toBe(1);
    expect(r.totalBytes).toBe(3e9);
    expect(r.items).toEqual([{ key: "s20", label: "Show (whole series)", sizeBytes: 3e9 }]);
  });

  it("hidden units not counted", () => {
    const r = effectiveSelection(new Set([1, 99]), new Set(), [unit({})], []);
    expect(r.unitIds).toEqual([1]);
    expect(r.count).toBe(1);
    expect(r.totalBytes).toBe(1e9);
  });
});
