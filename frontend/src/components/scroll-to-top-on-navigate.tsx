"use client";

import { useEffect, useLayoutEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import {
  clearNftsListScroll,
  isNftDetailPath,
  isNftsListPath,
  readNftsListScroll,
  restoreNftsListScroll,
  saveNftsListScroll,
} from "@/lib/nfts-scroll";

/**
 * Reset document scroll on client navigations so header scroll-timeline
 * starts fresh — except when returning from NFT detail → NFT list, where we
 * restore the previous catalog scroll position.
 */
export function ScrollToTopOnNavigate() {
  const pathname = usePathname();
  const prevPathRef = useRef(pathname);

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
    const prev = prevPathRef.current;
    prevPathRef.current = pathname;

    // List → detail: capture scroll while the window still sits at the list offset.
    if (isNftsListPath(prev) && isNftDetailPath(pathname)) {
      saveNftsListScroll();
    }

    // Detail → list: restore instead of jumping to top.
    if (isNftsListPath(pathname) && isNftDetailPath(prev)) {
      const saved = readNftsListScroll();
      if (saved && (saved.windowY > 0 || saved.mainY > 0)) {
        restoreNftsListScroll(saved);
        return;
      }
    }

    // Fresh entry to the list (home, gifts, tabs, …) — drop stale offset.
    if (isNftsListPath(pathname) && !isNftDetailPath(prev)) {
      clearNftsListScroll();
    }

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
