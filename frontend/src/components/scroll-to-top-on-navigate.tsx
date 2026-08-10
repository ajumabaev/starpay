"use client";

import { useEffect, useLayoutEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import {
  clearGiftsListScroll,
  isGiftDetailPath,
  isGiftsListPath,
  markGiftsListReturnPending,
  readGiftsListScroll,
  restoreGiftsListScroll,
  saveGiftsListScroll,
} from "@/lib/gifts-scroll";
import {
  clearNftsListScroll,
  clearNftsListSession,
  isNftDetailPath,
  isNftsListPath,
  markNftsListReturnPending,
  readNftsListScroll,
  restoreNftsListScroll,
  saveNftsListScroll,
} from "@/lib/nfts-scroll";

/**
 * Reset document scroll on client navigations so header scroll-timeline
 * starts fresh — except when returning from catalog detail → list
 * (NFT or Gifts), where we restore the previous scroll position.
 */
export function ScrollToTopOnNavigate() {
  const pathname = usePathname();
  const prevPathRef = useRef(pathname);
  const restoreCleanupRef = useRef<(() => void) | null>(null);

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
    restoreCleanupRef.current?.();
    restoreCleanupRef.current = null;

    const prev = prevPathRef.current;
    prevPathRef.current = pathname;

    const onNft = isNftsListPath(pathname) || isNftDetailPath(pathname);
    const wasOnNft = isNftsListPath(prev) || isNftDetailPath(prev);
    const onGifts = isGiftsListPath(pathname) || isGiftDetailPath(pathname);
    const wasOnGifts = isGiftsListPath(prev) || isGiftDetailPath(prev);

    // Left the NFT section — drop scroll + filters.
    if (wasOnNft && !onNft) {
      clearNftsListSession();
    }
    // Left the gifts section — drop scroll.
    if (wasOnGifts && !onGifts) {
      clearGiftsListScroll();
    }

    // NFT list → detail
    if (isNftsListPath(prev) && isNftDetailPath(pathname)) {
      saveNftsListScroll();
      markNftsListReturnPending();
    }

    // Gifts list → detail
    if (isGiftsListPath(prev) && isGiftDetailPath(pathname)) {
      saveGiftsListScroll();
      markGiftsListReturnPending();
    }

    // NFT detail → list: restore
    if (isNftsListPath(pathname) && isNftDetailPath(prev)) {
      const saved = readNftsListScroll();
      if (saved && (saved.windowY > 0 || saved.mainY > 0)) {
        restoreCleanupRef.current = restoreNftsListScroll(saved);
        return () => {
          restoreCleanupRef.current?.();
          restoreCleanupRef.current = null;
        };
      }
    }

    // Gifts detail → list: restore
    if (isGiftsListPath(pathname) && isGiftDetailPath(prev)) {
      const saved = readGiftsListScroll();
      if (saved && (saved.windowY > 0 || saved.mainY > 0)) {
        restoreCleanupRef.current = restoreGiftsListScroll(saved);
        return () => {
          restoreCleanupRef.current?.();
          restoreCleanupRef.current = null;
        };
      }
    }

    // Fresh entry to NFT list from outside detail
    if (isNftsListPath(pathname) && !isNftDetailPath(prev) && !isNftsListPath(prev)) {
      clearNftsListScroll();
    }

    // Fresh entry to gifts list from outside detail
    if (isGiftsListPath(pathname) && !isGiftDetailPath(prev) && !isGiftsListPath(prev)) {
      clearGiftsListScroll();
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
