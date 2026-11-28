import { useCallback, useEffect, useState } from "react";

export type Theme = "dark" | "light";

const EVENT = "sweeparr-theme";

export function readTheme(): Theme {
  try {
    return localStorage.getItem("theme") === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

/** Persist and apply a theme; every mounted useTheme (header toggle, settings select) follows. */
export function applyTheme(next: Theme): void {
  try {
    localStorage.setItem("theme", next);
  } catch {
    /* storage unavailable */
  }
  document.documentElement.dataset.theme = next;
  window.dispatchEvent(new CustomEvent<Theme>(EVENT, { detail: next }));
}

export function useTheme(): { theme: Theme; toggle: () => void } {
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => {
    const onChange = (e: Event) => setTheme((e as CustomEvent<Theme>).detail);
    window.addEventListener(EVENT, onChange);
    return () => window.removeEventListener(EVENT, onChange);
  }, []);
  const toggle = useCallback(() => applyTheme(readTheme() === "dark" ? "light" : "dark"), []);
  return { theme, toggle };
}
