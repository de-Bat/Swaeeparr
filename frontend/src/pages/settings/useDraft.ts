import { useCallback, useEffect, useMemo, useState } from "react";

/** Ask the browser to confirm leaving the page while there are unsaved changes. */
export function useUnsavedWarning(dirty: boolean): void {
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);
}

/**
 * Edits layered over the server state. `value` is the server state with the
 * draft applied; `dirty` is true only when a draft field differs from the
 * server; `reset` drops the draft so the form shows the (refreshed) server state.
 */
export function useDraft<T extends object>(server: T | undefined) {
  const [draft, setDraft] = useState<Partial<T>>({});
  const value = useMemo(() => (server ? { ...server, ...draft } : undefined), [server, draft]);
  const dirty = useMemo(() => {
    if (!server) return false;
    return (Object.keys(draft) as (keyof T)[]).some(
      (k) => JSON.stringify(draft[k]) !== JSON.stringify(server[k]),
    );
  }, [server, draft]);
  const patch = useCallback((p: Partial<T>) => setDraft((d) => ({ ...d, ...p })), []);
  const reset = useCallback(() => setDraft({}), []);
  useUnsavedWarning(dirty);
  return { value, dirty, patch, reset };
}
