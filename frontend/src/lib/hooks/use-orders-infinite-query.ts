"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { apiFetch } from "@/lib/api";
import type { Order, OrdersPage } from "@/lib/orders";
import { isQueryCacheFresh, peekQueryCache, writeQueryCache } from "@/lib/query-cache";

const PAGE_SIZE = 20;
const ORDERS_STALE_MS = 45_000;

type OrdersCache = {
  items: Order[];
  total: number;
};

/** Survive remounts even if a race briefly clears a key. */
const lastOrdersByKey = new Map<string, OrdersCache>();

function cacheKey(statusFilter: string) {
  return `orders:list:${statusFilter || "all"}`;
}

function readOrdersCache(key: string): OrdersCache | undefined {
  return peekQueryCache<OrdersCache>(key) ?? lastOrdersByKey.get(key);
}

function writeOrdersCache(key: string, data: OrdersCache): void {
  lastOrdersByKey.set(key, data);
  writeQueryCache(key, data);
}

export function useOrdersInfiniteQuery(statusFilter = "") {
  const key = cacheKey(statusFilter);
  const cached = readOrdersCache(key);

  const [items, setItems] = useState<Order[]>(() => cached?.items ?? []);
  const [total, setTotal] = useState(() => cached?.total ?? 0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(() => cached === undefined);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const loadingMoreRef = useRef(false);
  const pageRef = useRef(1);
  const totalRef = useRef(cached?.total ?? 0);
  const itemsLenRef = useRef(cached?.items.length ?? 0);
  const statusRef = useRef(statusFilter);
  const itemsRef = useRef(items);

  pageRef.current = page;
  totalRef.current = total;
  itemsLenRef.current = items.length;
  statusRef.current = statusFilter;
  itemsRef.current = items;

  const hasMore = items.length < total;

  const buildUrl = useCallback((pageNum: number) => {
    const params = new URLSearchParams({
      page: String(pageNum),
      page_size: String(PAGE_SIZE),
    });
    const status = statusRef.current.trim();
    if (status) params.set("status", status);
    return `/orders?${params.toString()}`;
  }, []);

  const reload = useCallback(async () => {
    const keyNow = cacheKey(statusRef.current);
    const hasItems = itemsRef.current.length > 0 || readOrdersCache(keyNow) != null;
    // Keep list visible while refreshing — no skeleton flash.
    if (!hasItems) setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<OrdersPage>(buildUrl(1));
      setItems(data.items);
      setTotal(data.total);
      setPage(1);
      writeOrdersCache(keyNow, {
        items: data.items,
        total: data.total,
      });
    } catch (err) {
      setError(err);
      throw err;
    } finally {
      setLoading(false);
    }
  }, [buildUrl]);

  const loadMore = useCallback(async () => {
    if (loadingMoreRef.current) return;
    if (itemsLenRef.current >= totalRef.current) return;

    loadingMoreRef.current = true;
    setLoadingMore(true);
    setError(null);
    try {
      const next = pageRef.current + 1;
      const data = await apiFetch<OrdersPage>(buildUrl(next));
      setItems((prev) => {
        const seen = new Set(prev.map((o) => o.id));
        const merged = [...prev, ...data.items.filter((o) => !seen.has(o.id))];
        writeOrdersCache(cacheKey(statusRef.current), {
          items: merged,
          total: data.total,
        });
        return merged;
      });
      setTotal(data.total);
      setPage(next);
    } catch (err) {
      setError(err);
    } finally {
      setLoadingMore(false);
      loadingMoreRef.current = false;
    }
  }, [buildUrl]);

  useEffect(() => {
    const hit = readOrdersCache(key);
    if (hit) {
      setItems(hit.items);
      setTotal(hit.total);
      setPage(1);
      setLoading(false);
      if (isQueryCacheFresh(key, ORDERS_STALE_MS)) return;
      void reload().catch(() => undefined);
      return;
    }

    setItems([]);
    setTotal(0);
    setPage(1);
    void reload().catch(() => undefined);
  }, [key, reload]);

  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || !hasMore) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) void loadMore();
      },
      { rootMargin: "240px" },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [hasMore, loadMore, items.length]);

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
