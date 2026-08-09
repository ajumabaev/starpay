"use client";

import { useEffect, useSyncExternalStore } from "react";

import {
  clearHeaderTitleOverride,
  getHeaderTitleState,
  setHeaderTitleLoading,
  setHeaderTitleOverride,
  subscribeHeaderTitle,
  type HeaderTitleState,
} from "@/lib/header-title-store";

/** Read the page-owned header title override (for AppHeader). */
export function useHeaderTitleState(): HeaderTitleState {
  return useSyncExternalStore(subscribeHeaderTitle, getHeaderTitleState, () => ({
    mode: "idle" as const,
  }));
}

/** @deprecated Prefer useHeaderTitleState. */
export function useHeaderTitleOverride() {
  const state = useHeaderTitleState();
  return state.mode === "title" ? state.title : null;
}

/**
 * While mounted, replace the AppHeader center title.
 * Pass `loading: true` to show a skeleton instead of the route fallback title.
 */
export function usePageHeaderTitle(
  title: string | null | undefined,
  opts?: { loading?: boolean },
) {
  const loading = Boolean(opts?.loading);

  useEffect(() => {
    if (loading) {
      setHeaderTitleLoading();
      return () => {
        clearHeaderTitleOverride();
      };
    }
    const next = (title || "").trim();
    if (!next) {
      clearHeaderTitleOverride();
      return;
    }
    setHeaderTitleOverride(next);
    return () => {
      clearHeaderTitleOverride();
    };
  }, [title, loading]);
}
