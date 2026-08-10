"use client";

import type { Ref } from "react";

type Props = {
  ref?: Ref<HTMLDivElement | null>;
  /** Usually `hasMore` — unmounting the anchor stops observing until remount. */
  active: boolean;
};

/**
 * Load-more trigger for infinite lists.
 *
 * Positioned out of flow so it never adds height or a flex/grid gap — an in-flow
 * spacer leaves a visible hole under the last row while more pages exist. The
 * nearest positioned ancestor must be `relative`; observers use a rootMargin of
 * a few hundred px, so bottom-anchoring still prefetches before the real end.
 *
 * Prefer gating load-more with `loadMoreEnabled` in the hook instead of flipping
 * `active` off/on — remounting the node requires a callback-ref observer rebind.
 */
export function InfiniteScrollAnchor({ ref, active }: Props) {
  if (!active) return null;
  return (
    <div
      ref={ref}
      className="pointer-events-none absolute inset-x-0 bottom-0 h-px"
      aria-hidden
    />
  );
}
