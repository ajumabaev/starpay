"use client";

import { useEffect, useState } from "react";

const OVERLAY_MS = 200;

/**
 * Keeps an overlay mounted through its exit animation.
 * `visible` flips true after paint so CSS transitions can run on open.
 */
export function useOverlayPresence(open: boolean, durationMs = OVERLAY_MS) {
  const [mounted, setMounted] = useState(open);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (open) {
      setMounted(true);
      const raf = window.requestAnimationFrame(() => {
        window.requestAnimationFrame(() => setVisible(true));
      });
      return () => window.cancelAnimationFrame(raf);
    }

    setVisible(false);
    const timer = window.setTimeout(() => setMounted(false), durationMs);
    return () => window.clearTimeout(timer);
  }, [open, durationMs]);

  return { mounted, visible, durationMs };
}
