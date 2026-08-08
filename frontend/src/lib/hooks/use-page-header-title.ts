"use client";

import { useEffect, useSyncExternalStore } from "react";

import {
  clearHeaderTitleOverride,
  getHeaderTitleOverride,
  setHeaderTitleOverride,
  subscribeHeaderTitle,
} from "@/lib/header-title-store";

/** Read the page-owned header title override (for AppHeader). */
export function useHeaderTitleOverride() {
  return useSyncExternalStore(subscribeHeaderTitle, getHeaderTitleOverride, () => null);
}

/** While mounted, replace the AppHeader center title with `title`. */
export function usePageHeaderTitle(title: string | null | undefined) {
  useEffect(() => {
    const next = (title || "").trim();
    if (!next) {
      clearHeaderTitleOverride();
      return;
    }
    setHeaderTitleOverride(next);
    return () => {
      clearHeaderTitleOverride();
    };
  }, [title]);
}
