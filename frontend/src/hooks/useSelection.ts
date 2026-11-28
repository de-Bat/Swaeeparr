import { useCallback, useState } from "react";

export interface Sized {
  unitId: number;
  sizeBytes: number;
}

export function useSelection() {
  const [selected, setSelected] = useState<Set<number>>(new Set());

  const toggle = useCallback((id: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }, []);

  /** Select or deselect several ids at once. */
  const setMany = useCallback((ids: number[], on: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      for (const id of ids) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }, []);

  const clear = useCallback(() => setSelected(new Set()), []);

  const totalBytes = useCallback(
    (units: Sized[]) => units.reduce((sum, u) => (selected.has(u.unitId) ? sum + u.sizeBytes : sum), 0),
    [selected],
  );

  return { selected, toggle, setMany, clear, totalBytes };
}
