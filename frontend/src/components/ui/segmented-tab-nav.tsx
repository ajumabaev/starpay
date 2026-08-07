"use client";

import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";

export type TabNavItem = {
  id: string;
  href: string;
  label: string;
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
              "flex h-[50px] flex-1 items-center justify-center rounded-full px-2 py-2",
              "text-center text-xs font-semibold transition sm:text-sm",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              active
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {item.label}
          </LocalizedLink>
        );
      })}
    </div>
  );
}
