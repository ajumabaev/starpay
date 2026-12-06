"use client";

import type { ReactNode } from "react";

import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";

export type TabNavItem = {
  id: string;
  href: string;
  label: string;
  /** Optional leading icon (left of label). */
  icon?: ReactNode;
};

export function SegmentedTabNav({
  items,
  activeId,
  ariaLabel,
}: {
  items: readonly TabNavItem[];
  activeId: string;
  ariaLabel: string;
}) {
  return (
    <div className="flex gap-1 rounded-full bg-surface p-1" role="tablist" aria-label={ariaLabel}>
      {items.map((item) => {
        const active = item.id === activeId;
        return (
          <LocalizedLink
            key={item.id}
            href={item.href}
            prefetch
            role="tab"
            aria-selected={active}
            className={cn(
              "flex h-[50px] flex-1 items-center justify-center gap-2 rounded-full px-2 py-2",
              "text-center text-xs font-semibold transition sm:text-sm",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              active
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {item.icon ? (
              <span className="inline-flex shrink-0 items-center justify-center" aria-hidden>
                {item.icon}
              </span>
            ) : null}
            <span className="truncate">{item.label}</span>
          </LocalizedLink>
        );
      })}
    </div>
  );
}
