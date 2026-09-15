"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import {
  isQueryCacheFresh,
  subscribePagedQueryCache,
  peekPagedQueryLast,
  peekQueryCache,
  fetchQueryCache,
  writePagedQueryLast,
  writeQueryCache,
  type PagedCacheShape,
} from "@/lib/query-cache";

export type PagedResult<T> = {
  items: T[];
  total: number;
};

type CacheShape<T> = PagedCacheShape<T>;

function readCache<T>(key: string): CacheShape<T> | undefined {
  return peekQueryCache<CacheShape<T>>(key) ?? peekPagedQueryLast<CacheShape<T>>(key);
}

function writeCache<T>(key: string, data: CacheShape<T>): void {
  writePagedQueryLast(key, data);
  writeQueryCache(key, data);
}

type Options<T> = {
  /** Stable cache key; changing it resets the list. */
  key: string | null;
  pageSize?: number;
  enabled?: boolean;
  /**
   * When false, IntersectionObserver stays attached but loadMore is a no-op.
   * Prefer this over unmounting the sentinel (unmount leaves the observer dead
   * if list state is cache-stable and effect deps do not change).
   */
  loadMoreEnabled?: boolean;
  /** Skip background refetch while cache is younger than this. Default 60s. */
  staleMs?: number;
  /**
   * When false, a cache hit never soft-refetches page 1 (order/pages stay put).
   * New rows only arrive via loadMore. Default true.
   */
  refetchOnMount?: boolean;
  fetchPage: (page: number, pageSize: number) => Promise<PagedResult<T>>;
  getItemId: (item: T) => string | number;
};

const IO_ROOT_MARGIN = "400px 0px";
const IO_PREFETCH_PX = 400;

/**
 * Shared infinite list: soft cache + IntersectionObserver load-more.
 * Remounts reuse cache immediately (no skeleton) and only soft-refetch when stale.
 */
export function useInfinitePagedQuery<T>({
  key,
  pageSize = 20,
  enabled = true,
  loadMoreEnabled = true,
  staleMs = 60_000,
  refetchOnMount = true,
  fetchPage,
  getItemId,
}: Options<T>) {
  const cached = key ? readCache<T>(key) : undefined;
  const [items, setItems] = useState<T[]>(() => cached?.items ?? []);
  const [total, setTotal] = useState(() => cached?.total ?? 0);
  const [page, setPage] = useState(() => cached?.page ?? 1);
  const [loading, setLoading] = useState(() => enabled && !!key && cached === undefined);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<unknown>(null);
  /** Track mounted sentinel node so remounts re-bind the observer. */
  const [sentinelEl, setSentinelEl] = useState<HTMLDivElement | null>(null);
  const sentinelRef = useCallback((node: HTMLDivElement | null) => {
    setSentinelEl(node);
  }, []);
  const loadingMoreRef = useRef(false);
  const pageRef = useRef(cached?.page ?? 1);
  const totalRef = useRef(cached?.total ?? 0);
  const itemsLenRef = useRef(cached?.items.length ?? 0);
  const keyRef = useRef(key);
  const itemsRef = useRef(items);
  const fetchRef = useRef(fetchPage);
  const idRef = useRef(getItemId);
  const pageSizeRef = useRef(pageSize);
  const staleMsRef = useRef(staleMs);
  const refetchOnMountRef = useRef(refetchOnMount);
  const loadMoreEnabledRef = useRef(loadMoreEnabled);

  pageRef.current = page;
  totalRef.current = total;
  itemsLenRef.current = items.length;
  keyRef.current = key;
  itemsRef.current = items;
  fetchRef.current = fetchPage;
  idRef.current = getItemId;
  pageSizeRef.current = pageSize;
  staleMsRef.current = staleMs;
  refetchOnMountRef.current = refetchOnMount;
  loadMoreEnabledRef.current = loadMoreEnabled;

  const hasMore = items.length < total;

  const reload = useCallback(async () => {
    const keyNow = keyRef.current;
    if (!keyNow || !enabled) return;
    const cachedNow = readCache<T>(keyNow);
    const hasItems = itemsRef.current.length > 0 || cachedNow != null;
    // Never flash skeleton when cache (even empty list) already exists.
    if (!hasItems) setLoading(true);
    setError(null);
    try {
      const data = await fetchQueryCache(keyNow, async () => {
        const page = await fetchRef.current(1, pageSizeRef.current);
        return { items: page.items, total: page.total, page: 1 };
      });
      setItems(data.items);
      setTotal(data.total);
      setPage(1);
      writeCache(keyNow, { items: data.items, total: data.total, page: 1 });
    } catch (err) {
      setError(err);
      throw err;
    } finally {
      setLoading(false);
    }
  }, [enabled]);

  const loadMore = useCallback(async () => {
    const keyNow = keyRef.current;
    if (!keyNow || !enabled) return;
    if (!loadMoreEnabledRef.current) return;
    if (loadingMoreRef.current) return;
    if (itemsLenRef.current >= totalRef.current) return;

    loadingMoreRef.current = true;
    setLoadingMore(true);
    setError(null);
    try {
      const next = pageRef.current + 1;
      const data = await fetchRef.current(next, pageSizeRef.current);
      // Empty page ⇒ stop paging even if total was optimistic/stale.
      const nextTotal =
        data.items.length === 0
          ? itemsLenRef.current
          : Number(data.total) || itemsLenRef.current;
      setItems((prev) => {
        const seen = new Set(prev.map((row) => String(idRef.current(row))));
        const merged = [
          ...prev,
          ...data.items.filter((row) => !seen.has(String(idRef.current(row)))),
        ];
        writeCache(keyNow, { items: merged, total: nextTotal, page: next });
        return merged;
      });
      setTotal(nextTotal);
      setPage(next);
    } catch (err) {
      setError(err);
    } finally {
      setLoadingMore(false);
      loadingMoreRef.current = false;
    }
  }, [enabled]);

  // Paint cached data before first paint when remounting / switching keys.
  useLayoutEffect(() => {
    if (!key || !enabled) return;
    const hit = readCache<T>(key);
    if (hit) {
      setItems(hit.items);
      setTotal(hit.total);
      setPage(hit.page ?? 1);
      setLoading(false);
      return;
    }
    // Cache miss (new filter/search/sort) — skeleton immediately, never empty flash.
    setItems([]);
    setTotal(0);
    setPage(1);
    pageRef.current = 1;
    totalRef.current = 0;
    itemsLenRef.current = 0;
    setLoading(true);
  }, [key, enabled]);

  useEffect(() => {
    if (!key || !enabled) {
      setLoading(false);
      return;
    }
    const hit = readCache<T>(key);
    if (hit) {
      setItems(hit.items);
      setTotal(hit.total);
      setPage(hit.page ?? 1);
      setLoading(false);
      if (!refetchOnMountRef.current) return;
      if (isQueryCacheFresh(key, staleMsRef.current)) return;
      void reload().catch(() => undefined);
      return;
    }
    void reload().catch(() => undefined);
  }, [key, enabled, reload]);

  // Instant list updates after local cache patches (buy/sell/unlist/withdraw).
  useEffect(() => {
    if (!key || !enabled) return;
    return subscribePagedQueryCache((prefix) => {
      const keyNow = keyRef.current;
      if (!keyNow || !keyNow.startsWith(prefix)) return;
      const hit = readCache<T>(keyNow);
      if (!hit) return;
      setItems(hit.items);
      setTotal(hit.total);
      setPage(hit.page ?? 1);
      pageRef.current = hit.page ?? 1;
      totalRef.current = hit.total;
      itemsLenRef.current = hit.items.length;
    });
  }, [key, enabled]);

  // Keep the observer attached across loadMore cycles. Disconnecting while the
  // sentinel stays intersecting means many browsers never fire again until the
  // user scrolls — which looked like "pagination died after a few instant loads".
  useEffect(() => {
    if (!sentinelEl || !hasMore || loading || !loadMoreEnabled) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        if (loadingMoreRef.current) return;
        void loadMore();
      },
      { root: null, rootMargin: IO_ROOT_MARGIN, threshold: 0 },
    );
    obs.observe(sentinelEl);
    return () => obs.disconnect();
  }, [sentinelEl, hasMore, loadMore, loading, loadMoreEnabled]);

  // Pump while the sentinel remains in the prefetch band (IO will not re-notify
  // if intersection never left). Also covers short filtered lists / post-stale remounts.
  useEffect(() => {
    if (!sentinelEl || !hasMore || loading || loadingMore || !loadMoreEnabled) return;
    const top = sentinelEl.getBoundingClientRect().top;
    if (top <= window.innerHeight + IO_PREFETCH_PX) {
      void loadMore();
    }
  }, [sentinelEl, hasMore, items.length, loading, loadingMore, loadMoreEnabled, loadMore]);

  const safeReload = useCallback(() => {
    void reload().catch(() => undefined);
  }, [reload]);

  return {
    items,
    total,
    loading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    reload: safeReload,
  };
}
