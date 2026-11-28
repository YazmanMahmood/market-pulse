"use client";

import { useCallback, useSyncExternalStore } from "react";

/**
 * Per-browser preferences.
 *
 * A handful of choices in this product are the reader's own and have no
 * endpoint behind them: the theme, which dashboard panels they want, their
 * alert thresholds, whether the sidebar is collapsed. They live in
 * `localStorage`, which means two problems a plain `useEffect` read does
 * not solve well.
 *
 * The first is hydration: the server has no storage, so reading during
 * render would make the server and client disagree. `useSyncExternalStore`
 * exists for exactly this and takes a separate server snapshot.
 *
 * The second is that two tabs of the same workspace should not disagree
 * either. Subscribing to `storage` keeps other tabs in step, and the local
 * listener set keeps components in this tab in step with each other — the
 * `storage` event does not fire in the tab that wrote.
 */

const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    // Private browsing, or storage blocked. Treated as "nothing stored",
    // which every caller already has to handle.
    return null;
  }
}

export function writeLocal(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // The choice still applies for this session; it will not survive a
    // reload. Better than taking the interaction down with it.
  }
  notify();
}

/**
 * The raw stored string, or null.
 *
 * Returns a string rather than a parsed object on purpose: the snapshot has
 * to be referentially stable between renders or React will loop, and a
 * freshly parsed object never is. Callers parse it with `useMemo`.
 */
export function useLocalValue(key: string): string | null {
  const getSnapshot = useCallback(() => read(key), [key]);
  return useSyncExternalStore(subscribe, getSnapshot, () => null);
}
