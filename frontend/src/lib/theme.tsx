"use client";

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react";

import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme-cookie";

export { THEME_COOKIE };
export type { ThemeChoice };

/**
 * Theme, without a flash and without an inline script.
 *
 * The usual no-flash trick is a blocking inline `<script>` in the document
 * head. This app's CSP ships `script-src 'self'` in production with no
 * 'unsafe-inline', so that script would simply be refused. Instead the
 * choice lives in a readable cookie, the server stamps `data-theme` onto
 * `<html>` while rendering, and the CSS resolves everything else. The
 * provider below only keeps React's idea of the choice in step with what is
 * already on the document.
 */
interface ThemeState {
  /** What the reader picked. "system" means "follow the OS". */
  choice: ThemeChoice;
  /** What is actually on screen right now. */
  resolved: "light" | "dark";
  setChoice: (next: ThemeChoice) => void;
}

const ThemeContext = createContext<ThemeState | null>(null);

const DARK_QUERY = "(prefers-color-scheme: dark)";

function subscribeToScheme(listener: () => void): () => void {
  if (typeof window === "undefined" || !window.matchMedia) return () => undefined;
  const query = window.matchMedia(DARK_QUERY);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}

function schemeSnapshot(): boolean {
  return Boolean(window.matchMedia?.(DARK_QUERY).matches);
}

/**
 * The OS preference, read through `useSyncExternalStore`.
 *
 * The server has no media query, so it gets its own snapshot (`false`) and
 * React reconciles after hydration without a mismatch warning. Reading it
 * into state from an effect instead would be a second render pass on every
 * mount, for a value that is already an external store.
 */
export function useSystemPrefersDark(): boolean {
  return useSyncExternalStore(subscribeToScheme, schemeSnapshot, () => false);
}

export function ThemeProvider({
  initial,
  children,
}: {
  initial: ThemeChoice;
  children: React.ReactNode;
}) {
  const [choice, setChoiceState] = useState<ThemeChoice>(initial);
  const systemDark = useSystemPrefersDark();

  const resolved: "light" | "dark" =
    choice === "system" ? (systemDark ? "dark" : "light") : choice;

  const setChoice = useCallback((next: ThemeChoice) => {
    setChoiceState(next);

    const root = document.documentElement;
    if (next === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", next);

    // A year, same-site, not httpOnly: the server has to read it while
    // rendering, and there is nothing sensitive in "the reader likes dark".
    const value = next === "system" ? "" : next;
    const maxAge = next === "system" ? 0 : 60 * 60 * 24 * 365;
    document.cookie = `${THEME_COOKIE}=${value}; path=/; max-age=${maxAge}; samesite=lax`;
  }, []);

  const value = useMemo(
    () => ({ choice, resolved, setChoice }),
    [choice, resolved, setChoice],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeState {
  const context = useContext(ThemeContext);
  if (!context) throw new Error("useTheme must be used inside a ThemeProvider");
  return context;
}
