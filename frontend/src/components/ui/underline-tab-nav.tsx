"use client";

import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";

export type UnderlineTabItem = {
  id: string;
  href: string;
  label: string;
};

/** Underline strip tabs (premium-service Orders Header style). */
export function UnderlineTabNav({
  items,
  activeId,
  ariaLabel,
  className,
}: {
  items: readonly UnderlineTabItem[];
  activeId: string;
  ariaLabel: string;
  className?: string;
}) {
  return (
    <div
      className={cn("border-b border-border/60", className)}
      role="tablist"
      aria-label={ariaLabel}
    >
      <div className="flex items-stretch">
        {items.map((tab) => {
          const active = tab.id === activeId;
          return (
            <LocalizedLink
              key={tab.id}
              href={tab.href}
              prefetch
              role="tab"
              aria-selected={active}
              className={cn(
                "flex h-11 flex-1 items-center justify-center border-b-2 px-2",
                "text-xs font-semibold transition",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                active
                  ? "border-foreground text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </LocalizedLink>
          );
        })}
      </div>
    </div>
  );
}
