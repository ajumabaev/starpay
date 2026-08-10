"use client";

import { useEffect, useRef } from "react";

import { cn } from "@/lib/cn";

type LottieAnimation = {
  destroy: () => void;
  resize?: () => void;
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
        rendererSettings: {
          preserveAspectRatio: "xMidYMid meet",
          progressiveLoad: true,
        },
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      } as any) as LottieAnimation;

      animationRef.current = animation;
      // Match parent box after SVG mounts (avoids intrinsic JSON size flash).
      animation.resize?.();

      const handleReady = () => {
        if (!cancelled) {
          animation.resize?.();
          onReady?.();
        }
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

  // Always fill the GiftAnimation box — never a hardcoded 200px that fights `size`.
  return (
    <div
      ref={containerRef}
      className={cn("h-full w-full", className)}
      style={{ width: "100%", height: "100%" }}
    />
  );
}
