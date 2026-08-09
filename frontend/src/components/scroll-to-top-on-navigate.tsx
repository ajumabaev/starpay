"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";

/**
 * Reset window scroll on every client navigation so header scroll-timeline
 * paint starts from the initial (transparent) background again.
 */
export function ScrollToTopOnNavigate() {
  const pathname = usePathname();

  useEffect(() => {
    const reset = () => {
      window.scrollTo({ top: 0, left: 0, behavior: "instant" as ScrollBehavior });
      document.documentElement.scrollTop = 0;
      document.body.scrollTop = 0;
      const main = document.getElementById("app-main");
      if (main) main.scrollTop = 0;
    };

    reset();
    // Next/Telegram sometimes restore scroll after paint — pin again next frames.
    const raf1 = window.requestAnimationFrame(reset);
    const t = window.setTimeout(reset, 0);
    return () => {
      window.cancelAnimationFrame(raf1);
      window.clearTimeout(t);
    };
  }, [pathname]);

  return null;
}
