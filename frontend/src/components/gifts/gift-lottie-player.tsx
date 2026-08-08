"use client";

import { useEffect, useRef } from "react";

import { cn } from "@/lib/cn";

type LottieAnimation = {
  destroy: () => void;
  addEventListener?: (eventName: string, callback: () => void) => void;
};

type Props = {
  animationData: object;
  className?: string;
  onReady?: () => void;
};

/** Plays TGS/Lottie JSON via lottie-web light build (no expression eval). */
export function GiftLottiePlayer({ animationData, className, onReady }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const animationRef = useRef<LottieAnimation | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let cancelled = false;

    void import("lottie-web/build/player/lottie_light").then((mod) => {
      if (cancelled || !containerRef.current) return;
      const lottie = mod.default;
      const animation = lottie.loadAnimation({
        container: containerRef.current,
        renderer: "svg",
        loop: true,
        autoplay: true,
        animationData,
      }) as LottieAnimation;

      animationRef.current = animation;

      const handleReady = () => {
        if (!cancelled) onReady?.();
      };
      animation.addEventListener?.("DOMLoaded", handleReady);
      animation.addEventListener?.("data_ready", handleReady);
      // Some Telegram clients never emit DOMLoaded for light builds — still reveal.
      window.setTimeout(handleReady, 80);
    });

    return () => {
      cancelled = true;
      animationRef.current?.destroy();
      animationRef.current = null;
    };
    // Intentionally omit onReady from deps — callers pass inline lambdas.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [animationData]);

  return <div ref={containerRef} className={cn("h-[200px] w-[200px]", className)} />;
}
