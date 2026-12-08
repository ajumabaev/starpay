"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import {
  fetchQueryCache,
  isQueryCacheFresh,
  peekQueryCache,
  writeQueryCache,
} from "@/lib/query-cache";

type UseCachedQueryOptions = {
  /** Serve cached data without skeleton; refetch after this age. Default 45s. */
  staleMs?: number;
  enabled?: boolean;
};

/**
 * Stale-while-revalidate query: show cached data immediately on revisit,
 * skeleton only when there is no cache / no in-memory data yet.
 */
export function useCachedQuery<T>(
  key: string | null,
  fetcher: () => Promise<T>,
  options: UseCachedQueryOptions = {},
) {
  const staleMs = options.staleMs ?? 45_000;
  const enabled = options.enabled ?? true;
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const dataRef = useRef<T | undefined>(undefined);

  const cached = key ? peekQueryCache<T>(key) : undefined;
  const [data, setData] = useState<T | undefined>(cached);
  const [loading, setLoading] = useState(enabled && !!key && cached === undefined);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<unknown>(null);

  dataRef.current = data;

  // When `enabled` flips on (e.g. feature flag / config arrives), hydrate from cache before paint.
  useLayoutEffect(() => {
    if (!key || !enabled) return;
    const hit = peekQueryCache<T>(key);
    if (hit === undefined) return;
    setData((prev) => (Object.is(prev, hit) ? prev : hit));
    setLoading(false);
  }, [enabled, key]);

  const reload = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (!key || !enabled) return;
      const hasCached = peekQueryCache<T>(key) !== undefined;
      const hasData = dataRef.current !== undefined || hasCached;
      // Never flash skeleton when we already have something to show.
      const silent = opts?.silent ?? hasData;

      if (!silent) setLoading(true);
      if (silent) setRefreshing(true);
      setError(null);

      try {
        const next = await fetchQueryCache(key, () => fetcherRef.current());
        setData((prev) => (Object.is(prev, next) ? prev : next));
      } catch (err) {
        setError(err);
        throw err;
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [enabled, key],
  );

  useEffect(() => {
    if (!key || !enabled) {
      setLoading(false);
      return;
    }

    const hit = peekQueryCache<T>(key);
    if (hit !== undefined) {
      setData((prev) => (Object.is(prev, hit) ? prev : hit));
      setLoading(false);
      if (isQueryCacheFresh(key, staleMs)) return;
      void reload({ silent: true }).catch(() => {
        /* surfaced via error state if needed */
      });
      return;
    }

    // Keep previous data across key-stable remounts only when we have none.
    if (dataRef.current === undefined) {
      setData(undefined);
      void reload({ silent: false }).catch(() => {
        /* surfaced via error state */
      });
      return;
    }

    void reload({ silent: true }).catch(() => {
      /* surfaced via error state */
    });
  }, [enabled, key, reload, staleMs]);

  const mutate = useCallback(
    (next: T | ((prev: T | undefined) => T)) => {
      if (!key) return;
      setData((prev) => {
        const value = typeof next === "function" ? (next as (p: T | undefined) => T)(prev) : next;
        writeQueryCache(key, value);
        return value;
      });
    },
    [key],
  );

  return {
    data,
    loading,
    refreshing,
    error,
    // Return the memoized callback directly — wrapping here recreates a new
    // function every render and breaks any useEffect that depends on `reload`.
    reload,
    mutate,
  };
}
