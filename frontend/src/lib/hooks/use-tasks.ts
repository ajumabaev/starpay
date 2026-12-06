"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { apiFetch } from "@/lib/api";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import {
  fetchQueryCache,
  invalidateQueryCache,
  peekQueryCache,
} from "@/lib/query-cache";
import {
  claimableTotalCount,
  type ClaimableItem,
  type ClaimablePage,
  type TaskItem,
  type TasksPage,
  type TasksTab,
} from "@/lib/tasks";

export function useTasksInfiniteQuery(tab: TasksTab, enabled = true) {
  const fetchPage = useCallback(
    async (page: number, pageSize: number) => {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
        tab,
      });
      const data = await apiFetch<TasksPage>(`/tasks?${params.toString()}`);
      return { items: data.items, total: data.total };
    },
    [tab],
  );

  return useInfinitePagedQuery<TaskItem>({
    key: enabled ? `tasks:list:${tab}` : null,
    enabled,
    pageSize: 5,
    staleMs: 60_000,
    fetchPage,
    getItemId: (item) => item.code,
  });
}

const TASK_SECTIONS: TasksTab[] = ["special", "referrals", "buys"];

export function tasksSectionCacheKey(tab: TasksTab): string {
  return `tasks:section:${tab}`;
}

export type TasksSectionsState = {
  special: TaskItem[];
  referrals: TaskItem[];
  buys: TaskItem[];
  loading: boolean;
  error: string | null;
  reload: () => Promise<void>;
};

async function fetchTabTasks(tab: TasksTab): Promise<TaskItem[]> {
  return fetchQueryCache(tasksSectionCacheKey(tab), async () => {
    const params = new URLSearchParams({
      page: "1",
      page_size: "50",
      tab,
    });
    const data = await apiFetch<TasksPage>(`/tasks?${params.toString()}`);
    return Array.isArray(data.items) ? data.items : [];
  });
}

/** Load all task tabs once (tasks are few; max page_size=50 covers each section). */
export function useAllTasksSections(enabled = true): TasksSectionsState {
  const peek = (tab: TasksTab) => peekQueryCache<TaskItem[]>(tasksSectionCacheKey(tab)) ?? [];
  const [special, setSpecial] = useState<TaskItem[]>(() => peek("special"));
  const [referrals, setReferrals] = useState<TaskItem[]>(() => peek("referrals"));
  const [buys, setBuys] = useState<TaskItem[]>(() => peek("buys"));
  const [loading, setLoading] = useState(
    () => Boolean(enabled) && peek("special").length + peek("referrals").length + peek("buys").length === 0,
  );
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  const reload = useCallback(async () => {
    invalidateQueryCache("tasks:");
    setNonce((n) => n + 1);
  }, []);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    const hasPeek =
      peek("special").length + peek("referrals").length + peek("buys").length > 0;
    if (!hasPeek) setLoading(true);
    setError(null);
    void Promise.all(TASK_SECTIONS.map((tab) => fetchTabTasks(tab)))
      .then(([s, r, b]) => {
        if (cancelled) return;
        setSpecial(s);
        setReferrals(r);
        setBuys(b);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : String(err || "error"));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, nonce]);

  return useMemo(
    () => ({ special, referrals, buys, loading, error, reload }),
    [special, referrals, buys, loading, error, reload],
  );
}

export function useClaimableInfiniteQuery(enabled = true) {
  const fetchPage = useCallback(async (page: number, pageSize: number) => {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    const data = await apiFetch<ClaimablePage>(`/rewards/claimable?${params.toString()}`);
    return { items: data.items, total: claimableTotalCount(data) };
  }, []);

  return useInfinitePagedQuery<ClaimableItem>({
    key: enabled ? "rewards:claimable" : null,
    enabled,
    pageSize: 20,
    fetchPage,
    getItemId: (item) => item.id,
  });
}
