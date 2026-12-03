"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

import { LANDING_HEADER_BG_FADE_PX } from "@/components/landing/landing-layout";

const DIRECTION_DELTA = 14;
const PIN_TOP_PX = 72;

function supportsScrollTimeline(): boolean {
  return (
    typeof CSS !== "undefined" &&
    typeof CSS.supports === "function" &&
    CSS.supports("animation-timeline", "scroll(root)")
  );
}

export function useLandingHeaderScroll(headerRef: RefObject<HTMLElement | null>) {
  const [hidden, setHidden] = useState(false);
  const lastY = useRef(0);
  const useTimeline = useRef(supportsScrollTimeline());

  useEffect(() => {
    const header = headerRef.current;

    const apply = (y: number, delta: number) => {
      if (!useTimeline.current && header) {
        const progress = Math.min(1, Math.max(0, y / LANDING_HEADER_BG_FADE_PX));
        header.style.setProperty("--header-scroll-progress", progress.toFixed(4));
      }

      if (y <= PIN_TOP_PX) {
        setHidden(false);
      } else if (delta > DIRECTION_DELTA) {
        setHidden(true);
      } else if (delta < -DIRECTION_DELTA) {
        setHidden(false);
      }
    };

    const sync = (withDelta: boolean) => {
      const y = window.scrollY;
      const delta = withDelta ? y - lastY.current : 0;
      apply(y, delta);
      lastY.current = y;
    };

    sync(false);
    const onScroll = () => sync(true);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [headerRef]);

  return { hidden };
}