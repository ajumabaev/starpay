"use client";

import { Gift } from "@phosphor-icons/react";
import type { ReactNode } from "react";

import { GiveawayTicketsInGiveawayChip } from "@/components/tasks/giveaway-tickets-in-giveaway-chip";
import { formatInteger } from "@/lib/numbers";

type GiveawayPrizesSectionHeaderProps = {
  /** Fixed copy from i18n (`giveawaysPrizesSectionTitle`) — not a giveaway name from the API. */
  sectionTitle: string;
  prizeCount: number;
  yourTickets?: number;
  yourTicketsLabel?: string;
  className?: string;
  trailing?: ReactNode;
};

/** Heading row above a giveaway prize grid (list card + detail). */
export function GiveawayPrizesSectionHeader({
  sectionTitle,
  prizeCount,
  yourTickets = 0,
  yourTicketsLabel = "",
  className,
  trailing,
}: GiveawayPrizesSectionHeaderProps) {
  const joinedChip =
    trailing ??
    (yourTickets > 0 && yourTicketsLabel ? (
      <GiveawayTicketsInGiveawayChip count={yourTickets} labelTemplate={yourTicketsLabel} />
    ) : null);

  const titleBlock = (
    <>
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
    </>
  );

  if (joinedChip) {
    return (
      <div className={className ?? "flex min-w-0 items-center justify-between gap-2"}>
        <div className="flex min-w-0 flex-1 items-center gap-2">{titleBlock}</div>
        {joinedChip}
      </div>
    );
  }

  return (
    <div className={className ?? "flex min-w-0 items-center gap-2"}>{titleBlock}</div>
  );
}