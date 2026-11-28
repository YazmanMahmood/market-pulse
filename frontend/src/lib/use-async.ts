"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError } from "@/lib/api";

export type AsyncStatus = "loading" | "ready" | "error";

/** Dependencies must be primitives: they are joined into the request key. */
export type Dep = string | number | boolean | null | undefined;

export interface AsyncResult<T> {
  data: T | null;
  status: AsyncStatus;
  error: string | null;
  /** True while a refetch is in flight over data that is already on screen. */
  refreshing: boolean;
  reload: () => void;
  /** Local, optimistic update. Replaced by the next successful load. */
  set: (next: T | null | ((current: T | null) => T | null)) => void;
}

export function describeError(caught: unknown): string {
  if (caught instanceof ApiError) return caught.message;
  if (caught instanceof Error) return caught.message;
  return "Something went wrong.";
}

const SEPARATOR = "␟";

/**
 * One request, with the three states every panel in this product needs.
 *
 * The distinction that matters is `status === "loading"` (nothing on screen
 * yet, show a skeleton) versus `refreshing` (data is on screen and being
 * replaced, dim it but do not blank it). Blanking a populated panel on
 * every filter change is what makes a dashboard feel broken.
 *
 * Both are *derived*, not set from inside the effect. The last settled
 * result carries the request key it answered; comparing that key with the
 * one this render wants is what tells us a request is in flight. Setting a
 * "loading" flag at the top of the effect instead would mean an extra
 * render pass on every dependency change, and React's lint rules are right
 * to object to it.
 *
 * `deps` is the dependency list for the fetcher. It must contain primitives
 * only — they become the request key, and an object would make every render
 * a new key.
 */
export function useAsync<T>(
  fetcher: () => Promise<T>,
  deps: readonly Dep[] = [],
  options: { enabled?: boolean } = {},
): AsyncResult<T> {
  const enabled = options.enabled ?? true;

  const [nonce, setNonce] = useState(0);
  const [settled, setSettled] = useState<{
    key: string;
    data: T | null;
    error: string | null;
  } | null>(null);

  // Joined during render rather than memoised: it is a handful of
  // primitives, and strings compare by value in a dependency list, so the
  // effect below still only re-runs when something actually changed.
  const key = [...deps.map((dep) => String(dep)), nonce].join(SEPARATOR);

  useEffect(() => {
    if (!enabled) return;

    let cancelled = false;

    fetcher()
      .then((result) => {
        if (!cancelled) setSettled({ key, data: result, error: null });
      })
      .catch((caught: unknown) => {
        // An error keeps whatever is already on screen and surfaces itself
        // beside it; an error with nothing on screen becomes the state.
        if (!cancelled) {
          setSettled((current) => ({
            key,
            data: current?.data ?? null,
            error: describeError(caught),
          }));
        }
      });

    return () => {
      cancelled = true;
    };
    // `fetcher` is deliberately absent: an inline arrow is a new function on
    // every render, and re-running on its identity would loop. The key is
    // what decides when the request is stale.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);

  const inFlight = enabled && settled?.key !== key;
  const data = settled?.data ?? null;
  const error = inFlight ? null : (settled?.error ?? null);

  const status: AsyncStatus = inFlight
    ? data === null
      ? "loading"
      : "ready"
    : error !== null && data === null
      ? "error"
      : "ready";

  const reload = useCallback(() => setNonce((value) => value + 1), []);

  const set = useCallback(
    (next: T | null | ((current: T | null) => T | null)) => {
      setSettled((current) => ({
        key: current?.key ?? key,
        error: current?.error ?? null,
        data:
          typeof next === "function"
            ? (next as (c: T | null) => T | null)(current?.data ?? null)
            : next,
      }));
    },
    [key],
  );

  return {
    data,
    status,
    error,
    refreshing: inFlight && data !== null,
    reload,
    set,
  };
}

/** A value that only settles after the reader stops typing. */
export function useDebounced<T>(value: T, delayMs = 300): T {
  const [settled, setSettled] = useState(value);

  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);

  return settled;
}
