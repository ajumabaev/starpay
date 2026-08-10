"use client";

import { ListBullets } from "@phosphor-icons/react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";

const PAGE_SIZE = 24;

type Props = {
  /** Total option count (for reset when list identity changes). */
  total: number;
  loading?: boolean;
  emptyLabel: string;
  children: (visibleCount: number) => ReactNode;
  className?: string;
  /**
   * `fill` — occupy parent height and scroll inside (sheet already sized).
   * `bounded` — own max-height via `maxHeightClassName`.
   */
  layout?: "fill" | "bounded";
  /** Used when layout="bounded". Prefer % so nested panels don't cover the device. */
  maxHeightClassName?: string;
};

function nearestScrollRoot(el: HTMLElement | null): Element | null {
  let node: HTMLElement | null = el;
  while (node) {
    const { overflowY } = window.getComputedStyle(node);
    if (overflowY === "auto" || overflowY === "scroll" || overflowY === "overlay") {
      return node;
    }
    node = node.parentElement;
  }
  return null;
}

/**
 * Shared list chrome for NFT facet / filter ActionSheets:
 * skeleton on first load, empty slot when no options, client-side pagination
 * with a bottom skeleton while revealing the next page.
 */
export function NftFacetOptionsList({
  total,
  loading = false,
  emptyLabel,
  children,
  className,
  layout = "bounded",
  maxHeightClassName = "max-h-[55%]",
}: Props) {
  const [visible, setVisible] = useState(PAGE_SIZE);
  const [loadingMore, setLoadingMore] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const loadingMoreRef = useRef(false);

  useEffect(() => {
    setVisible(PAGE_SIZE);
    setLoadingMore(false);
    loadingMoreRef.current = false;
  }, [total]);

  const hasMore = !loading && total > 0 && visible < total;

  useEffect(() => {
    const sentinel = sentinelRef.current;
    const self = scrollRef.current;
    if (!sentinel || !hasMore) return;

    const root =
      layout === "fill"
        ? self
        : self && (window.getComputedStyle(self).overflowY === "auto" ||
            window.getComputedStyle(self).overflowY === "scroll")
          ? self
          : nearestScrollRoot(self);

    const io = new IntersectionObserver(
      (entries) => {
        if (!entries[0]?.isIntersecting || loadingMoreRef.current) return;
        loadingMoreRef.current = true;
        setLoadingMore(true);
        window.setTimeout(() => {
          setVisible((n) => Math.min(n + PAGE_SIZE, total));
          setLoadingMore(false);
          loadingMoreRef.current = false;
        }, 140);
      },
      { root: root ?? null, rootMargin: "96px 0px", threshold: 0 },
    );
    io.observe(sentinel);
    return () => io.disconnect();
  }, [hasMore, total, visible, layout]);

  if (loading) {
    return (
      <div
        className={cn(
          "flex flex-col gap-2 pb-1 pt-1",
          layout === "fill" && "h-full min-h-0",
          className,
        )}
        aria-busy
        aria-label="Loading"
      >
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-12 w-full rounded-full" />
        ))}
      </div>
    );
  }

  if (total <= 0) {
    return (
      <div
        className={cn(
          "flex flex-col items-center justify-center gap-3 px-4 py-8",
          layout === "fill" && "h-full min-h-0",
          className,
        )}
      >
        <span
          className="inline-flex h-14 w-14 shrink-0 items-center justify-center rounded-full text-primary"
          style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
          aria-hidden
        >
          <ListBullets size={28} weight="duotone" />
        </span>
        <p className="text-center text-sm text-muted-foreground">{emptyLabel}</p>
      </div>
    );
  }

  return (
    <div
      ref={scrollRef}
      className={cn(
        "flex flex-col gap-2 overscroll-contain pb-1 pt-1 [-webkit-overflow-scrolling:touch]",
        layout === "fill"
          ? "h-full min-h-0 overflow-y-auto"
          : cn("overflow-y-auto", maxHeightClassName),
        className,
      )}
    >
      {children(visible)}
      {loadingMore ? (
        <>
          <Skeleton className="h-12 w-full shrink-0 rounded-full" />
          <Skeleton className="h-12 w-full shrink-0 rounded-full" />
        </>
      ) : null}
      {hasMore ? <div ref={sentinelRef} className="h-px w-full shrink-0" aria-hidden /> : null}
    </div>
  );
}
