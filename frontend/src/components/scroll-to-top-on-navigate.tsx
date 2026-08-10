"use client";

import { useEffect, useLayoutEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import {
  clearGiftsListScroll,
  isGiftDetailPath,
  isGiftsListPath,
  isGiftsListReturnPending,
  markGiftsListReturnPending,
  saveGiftsListScroll,
} from "@/lib/gifts-scroll";
import {
  clearNftsListScroll,
  clearNftsListSession,
  isNftDetailPath,
  isNftsListPath,
  isNftsListReturnPending,
  markNftsListReturnPending,
  saveNftsListScroll,
} from "@/lib/nfts-scroll";

/**
 * Reset document scroll on client navigations — except when returning from
 * catalog detail → list. In that case we skip the reset; the list page restores
 * scroll after its rows are painted (pixel + card anchor).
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

    const onNft = isNftsListPath(pathname) || isNftDetailPath(pathname);
    const wasOnNft = isNftsListPath(prev) || isNftDetailPath(prev);
    const onGifts = isGiftsListPath(pathname) || isGiftDetailPath(pathname);
    const wasOnGifts = isGiftsListPath(prev) || isGiftDetailPath(prev);

    if (wasOnNft && !onNft) clearNftsListSession();
    if (wasOnGifts && !onGifts) clearGiftsListScroll();

    if (isNftsListPath(prev) && isNftDetailPath(pathname)) {
      saveNftsListScroll();
      markNftsListReturnPending();
    }

    if (isGiftsListPath(prev) && isGiftDetailPath(pathname)) {
      saveGiftsListScroll();
      markGiftsListReturnPending();
    }

    // Detail → list: do NOT reset to top — list page owns restore after paint.
    if (
      (isNftsListPath(pathname) && isNftDetailPath(prev)) ||
      (isGiftsListPath(pathname) && isGiftDetailPath(prev))
    ) {
      return;
    }

    // Still returning (pending flag) and landing on list — never reset.
    if (
      (isNftsListPath(pathname) && isNftsListReturnPending()) ||
      (isGiftsListPath(pathname) && isGiftsListReturnPending())
    ) {
      return;
    }

    if (isNftsListPath(pathname) && !isNftDetailPath(prev) && !isNftsListPath(prev)) {
      clearNftsListScroll();
    }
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
