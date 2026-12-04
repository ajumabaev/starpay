"use client";

import { useLayoutEffect, useSyncExternalStore } from "react";

import {
  useBottomCtaBarModel,
  useBottomCtaOverlayHidden,
} from "@/components/layout/bottom-cta-bar";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";

let inlineCount = 0;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** True while a page renders its own desktop CTA — the main footer CTA steps aside. */
export function useDesktopInlineCtaActive(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => inlineCount > 0,
    () => false,
  );
}

/** Desktop: page CTA inside the right column of split layouts (instead of the main footer). */
export function DesktopInlineCta() {
  const desktop = useBrowserDesktopShell();
  const hidden = useBottomCtaOverlayHidden();
  const bar = useBottomCtaBarModel();

  useLayoutEffect(() => {
    if (!desktop) return;
    inlineCount += 1;
    emit();
    return () => {
      inlineCount -= 1;
      emit();
    };
  }, [desktop]);

  if (!desktop || hidden || !bar) return null;

  return (
    <div className="hidden pt-2 lg:block" aria-label={bar.label}>
      {bar.content}
    </div>
  );
}
