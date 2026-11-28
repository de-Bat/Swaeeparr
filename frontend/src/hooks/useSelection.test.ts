import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useSelection } from "./useSelection";

describe("useSelection", () => {
  it("toggles, sums bytes of selected units and clears", () => {
    const { result } = renderHook(() => useSelection());
    const units = [
      { unitId: 1, sizeBytes: 4_200_000_000 },
      { unitId: 2, sizeBytes: 1_000_000_000 },
      { unitId: 3, sizeBytes: 9 },
    ];
    act(() => result.current.toggle(1));
    act(() => result.current.toggle(2));
    expect(result.current.totalBytes(units)).toBe(5_200_000_000);
    act(() => result.current.toggle(1));
    expect(result.current.selected.has(1)).toBe(false);
    act(() => result.current.clear());
    expect(result.current.selected.size).toBe(0);
  });
});
