"use client";

import { Gift } from "@phosphor-icons/react";

import { formatInteger } from "@/lib/numbers";

type GiveawayPrizesSectionHeaderProps = {
  /** Fixed copy from i18n (`giveawaysPrizesSectionTitle`) — not a giveaway name from the API. */
  sectionTitle: string;
  prizeCount: number;
  className?: string;
};

/** Heading row above a giveaway prize grid (list card + detail). */
export function GiveawayPrizesSectionHeader({
  sectionTitle,
  prizeCount,
  className,
}: GiveawayPrizesSectionHeaderProps) {
  return (
    <div className={className ?? "flex min-w-0 items-center gap-2"}>
      <Gift size={18} weight="fill" className="shrink-0 text-primary" aria-hidden />
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <h3 className="min-w-0 truncate text-sm font-semibold tracking-tight text-foreground">
          {sectionTitle}
        </h3>
        <span
          className="inline-flex shrink-0 items-center justify-center rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums text-primary"
          style={{ backgroundColor: "color-mix(in srgb, var(--primary) 16%, transparent)" }}
        >
          {formatInteger(prizeCount)}
        </span>
      </div>
    </div>
  );
}