"use client";

import { useEffect, useRef } from "react";

/**
 * Refetch when a card payment window closes — timer is never shown in UI.
 * Matches buy-order pending TTL behaviour (backend also lazy-expires on read).
 */
export function usePaymentExpiryReload(
  expiresAt: string | null | undefined,
  reload: () => void,
  enabled = true,
) {
  const reloadRef = useRef(reload);
  reloadRef.current = reload;

  useEffect(() => {
    if (!enabled || !expiresAt) return;
    const expiresMs = new Date(expiresAt).getTime();
    if (!Number.isFinite(expiresMs)) return;

    const schedule = () => {
      const delay = expiresMs - Date.now();
      if (delay <= 0) {
        void reloadRef.current();
        return undefined;
      }
      return window.setTimeout(() => void reloadRef.current(), delay + 300);
    };

    let timer = schedule();
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      if (timer != null) window.clearTimeout(timer);
      timer = schedule();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      if (timer != null) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [enabled, expiresAt]);
}
