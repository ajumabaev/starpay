"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { cn } from "@/lib/cn";

const DEFAULT_FADE_PX = 20;

function edgeMask(left: boolean, right: boolean, fadePx: number): string | undefined {
  if (!left && !right) return undefined;
  if (left && right) {
    return `linear-gradient(to right, transparent, #000 ${fadePx}px, #000 calc(100% - ${fadePx}px), transparent)`;
  }
  if (left) {
    return `linear-gradient(to right, transparent, #000 ${fadePx}px, #000 100%)`;
  }
  return `linear-gradient(to right, #000 0%, #000 calc(100% - ${fadePx}px), transparent)`;
}

type Props = {
  children: ReactNode;
  className?: string;
  /** Soft dissolve width at each overflowing edge. */
  fadePx?: number;
};

/**
 * Horizontal scroller with soft edge fade when content is clipped
 * (same dissolve idea as NFT/gift hero masks).
 */
export function HorizontalScrollFade({
  children,
  className,
  fadePx = DEFAULT_FADE_PX,
}: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  const update = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const { scrollLeft, scrollWidth, clientWidth } = el;
    const maxScroll = scrollWidth - clientWidth;
    const next = {
      left: scrollLeft > 1,
      right: maxScroll > 1 && scrollLeft < maxScroll - 1,
    };
    setEdges((prev) =>
      prev.left === next.left && prev.right === next.right ? prev : next,
    );
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    update();
    const raf = window.requestAnimationFrame(update);

    el.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(update) : null;
    ro?.observe(el);

    return () => {
      window.cancelAnimationFrame(raf);
      el.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      ro?.disconnect();
    };
  }, [update]);

  const mask = edgeMask(edges.left, edges.right, fadePx);
  const style: CSSProperties | undefined = mask
    ? { maskImage: mask, WebkitMaskImage: mask }
    : undefined;

  return (
    <div
      ref={ref}
      className={cn(
        "flex overflow-x-auto",
        "[-ms-overflow-style:none] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden",
        className,
      )}
      style={style}
    >
      {children}
    </div>
  );
}
