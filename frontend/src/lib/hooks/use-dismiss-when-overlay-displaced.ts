"use client";

import { useEffect, useSyncExternalStore } from "react";

import { getActiveOverlayId, subscribeOverlay } from "@/lib/overlay-store";
import { isOnboardingOverlayId } from "@/lib/onboarding/overlay-ids";

function getActiveOverlayIdForDismiss(): string | null {
  const id = getActiveOverlayId();
  if (isOnboardingOverlayId(id)) return null;
  return id;
}

/**
 * When another modal/sheet claims exclusivity, call onClose so parent state
 * drops `open` and only one overlay stays visible.
 * Onboarding spotlights are excluded — they highlight targets inside sheets.
 */
export function useDismissWhenOverlayDisplaced(
  open: boolean,
  overlayId: string,
  onClose: () => void,
) {
  const activeId = useSyncExternalStore(
    subscribeOverlay,
    getActiveOverlayIdForDismiss,
    () => null,
  );

  useEffect(() => {
    if (!open) return;
    if (activeId != null && activeId !== overlayId) onClose();
  }, [activeId, open, overlayId, onClose]);
}
