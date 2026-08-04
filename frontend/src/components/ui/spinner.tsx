"use client";

import { useEffect, useRef } from "react";

import { cn } from "@/lib/cn";

/** JS-driven rotate — survives Android “animator scale=off” and flaky SVG CSS in Telegram WebView. */
function useSpin(periodMs = 1150) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const deg = (((now - start) % periodMs) / periodMs) * 360;
      node.style.transform = `rotate(${deg}deg)`;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [periodMs]);

  return ref;
}

export function Spinner({
  size = 56,
  className,
  label = "Loading",
}: {
  size?: number;
  className?: string;
  label?: string;
}) {
  const spinRef = useSpin();

  return (
    <div
      ref={spinRef}
      className={cn("starpay-splash-spinner", className)}
      style={{ width: size, height: size }}
      aria-label={label}
      role="status"
    >
      <svg width={size} height={size} viewBox="0 0 56 56" fill="none" aria-hidden>
        <circle
          className="starpay-splash-spinner__track"
          cx="28"
          cy="28"
          r="22"
          stroke="currentColor"
          strokeWidth="5"
          strokeOpacity="0.18"
        />
        <circle
          className="starpay-splash-spinner__arc"
          cx="28"
          cy="28"
          r="22"
          stroke="currentColor"
          strokeWidth="5"
          strokeLinecap="round"
        />
      </svg>
    </div>
  );
}
