import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type ThemeMode = "light" | "dark" | "auto";
export type ResolvedTheme = "light" | "dark";

const THEME_STORAGE_KEY = "rp.theme_mode";

/**
 * Resolve effective theme using local wall clock for "auto" mode:
 * - Daylight Sun hours [06:00, 18:00) -> light theme
 * - Evening / Night [18:00, 06:00) -> dark theme
 */
export function resolveThemeForDate(mode: ThemeMode, now: Date = new Date()): ResolvedTheme {
  if (mode === "light" || mode === "dark") {
    return mode;
  }
  const hour = now.getHours();
  return hour >= 6 && hour < 18 ? "light" : "dark";
}

function readStoredThemeMode(): ThemeMode {
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (raw === "light" || raw === "dark" || raw === "auto") {
      return raw;
    }
  } catch {
    // Ignore storage access errors
  }
  return "auto";
}

export interface ThemeContextValue {
  mode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  setMode: (nextMode: ThemeMode) => void;
  cycleMode: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(() => readStoredThemeMode());
  const [tick, setTick] = useState<number>(() => Date.now());

  const resolvedTheme = useMemo(
    () => resolveThemeForDate(mode, new Date(tick)),
    [mode, tick],
  );

  const setMode = useCallback((nextMode: ThemeMode) => {
    setModeState(nextMode);
    setTick(Date.now());
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, nextMode);
    } catch {
      // Ignore storage failures in private browsing
    }
  }, []);

  const cycleMode = useCallback(() => {
    setMode(mode === "light" ? "dark" : mode === "dark" ? "auto" : "light");
  }, [mode, setMode]);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", resolvedTheme === "dark");
    root.setAttribute("data-theme", resolvedTheme);
    root.setAttribute("data-theme-mode", mode);
  }, [mode, resolvedTheme]);

  useEffect(() => {
    if (mode !== "auto") {
      return undefined;
    }
    const timer = window.setInterval(() => {
      setTick(Date.now());
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [mode]);

  const value = useMemo<ThemeContextValue>(
    () => ({ mode, resolvedTheme, setMode, cycleMode }),
    [mode, resolvedTheme, setMode, cycleMode],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used inside ThemeProvider.");
  }
  return ctx;
}
