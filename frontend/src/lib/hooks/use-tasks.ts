"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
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
