"use client";

import { useEffect, useLayoutEffect } from "react";
import { usePathname } from "next/navigation";

/**
 * Reset document scroll on every client navigation so header scroll-timeline
 * (and any scroll-linked UI) starts from the initial (transparent) state.
 */
export function ScrollToTopOnNavigate() {
  const pathname = usePathname();

  useEffect(() => {
    try {
      if ("scrollRestoration" in window.history) {
        window.history.scrollRestoration = "manual";
      }
    } catch {
      /* ignore */
    }
  }, []);

  useLayoutEffect(() => {
    const reset = () => {
      window.scrollTo(0, 0);
      document.documentElement.scrollTop = 0;
      document.body.scrollTop = 0;
      const main = document.getElementById("app-main");
      if (main) main.scrollTop = 0;
    };

    reset();
    const raf1 = window.requestAnimationFrame(() => {
      reset();
      window.requestAnimationFrame(reset);
    });
    const t0 = window.setTimeout(reset, 0);
    const t1 = window.setTimeout(reset, 50);
    const t2 = window.setTimeout(reset, 120);
    return () => {
      window.cancelAnimationFrame(raf1);
      window.clearTimeout(t0);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [pathname]);

  return null;
}
