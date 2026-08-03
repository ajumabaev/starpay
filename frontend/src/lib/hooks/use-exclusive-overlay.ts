"use client";

import { useCallback, useSyncExternalStore } from "react";

import {
  claimOverlay,
  getActiveOverlayId,
  releaseOverlay,
  subscribeOverlay,
} from "@/lib/overlay-store";

/**
 * Boolean open state backed by the global exclusive overlay store.
 * Opening this id closes any other open modal/sheet.
 */
export function useExclusiveOverlay(id: string) {
  const activeId = useSyncExternalStore(subscribeOverlay, getActiveOverlayId, () => null);
  const open = activeId === id;

  // Stable setter: must NOT depend on activeId, or consumers' useEffects that list
  // setOpen in deps will re-fire on open/close and immediately dismiss the overlay.
  const setOpen = useCallback((next: boolean | ((prev: boolean) => boolean)) => {
    const currentlyOpen = getActiveOverlayId() === id;
    const resolved = typeof next === "function" ? next(currentlyOpen) : next;
    if (resolved) claimOverlay(id);
    else releaseOverlay(id);
  }, [id]);

  return [open, setOpen] as const;
}
