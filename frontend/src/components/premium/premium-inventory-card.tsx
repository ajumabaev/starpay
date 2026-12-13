"use client";

import { PREMIUM_MONTHS } from "@/components/home/buy-premium-form";
import {
  isInventoryPremiumGrantInStock,
  type InventoryPremiumGrant,
} from "@/lib/inventory-premium";
import { premiumPeriodLabel } from "@/lib/i18n";
import { cn } from "@/lib/cn";

const MONTH_RANK = new Map<number, number>(PREMIUM_MONTHS.map((m, i) => [m, i]));

/** Same chrome as giveaways tickets help sheet step icons. */
const HELP_LAYER_ICON_BOX =
  "inline-flex size-12 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--primary)_18%,transparent)] text-primary";

/** Stack identical premium periods (3 / 6 / 12) — same variants as /premium. */
export function groupInventoryPremiumGrants(
  items: InventoryPremiumGrant[],
): { months: number; count: number }[] {
  const counts = new Map<number, number>();
  for (const item of items) {
    if (!isInventoryPremiumGrantInStock(item)) continue;
    const months = item.premium_months;
    counts.set(months, (counts.get(months) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([months, count]) => ({ months, count }))
    .sort((a, b) => {
      const ra = MONTH_RANK.get(a.months) ?? 99;
      const rb = MONTH_RANK.get(b.months) ?? 99;
      if (ra !== rb) return ra - rb;
      return b.months - a.months;
    });
}

export function PremiumInventoryCard({
  months,
  count,
  t,
  className,
}: {
  months: number;
  count: number;
  t: Record<string, string>;
  className?: string;
}) {
  const periodLabel = premiumPeriodLabel(t, months);

  return (
    <article
      className={cn(
        "relative flex min-h-24 items-center overflow-hidden rounded-[14px] bg-surface px-5 py-4 transition hover:bg-surface-hover",
        className,
      )}
    >
      <div className="flex w-full items-center gap-4">
        <span className={HELP_LAYER_ICON_BOX} aria-hidden>
          <span className="text-sm font-bold tabular-nums leading-none">×{count}</span>
        </span>
        <p className="min-w-0 flex-1 truncate text-xl font-bold leading-tight tracking-tight text-foreground sm:text-[1.375rem]">
          {periodLabel}
        </p>
      </div>
    </article>
  );
}

export function premiumInventoryCardSkeletonClass() {
  return "min-h-24 rounded-[14px]";
}