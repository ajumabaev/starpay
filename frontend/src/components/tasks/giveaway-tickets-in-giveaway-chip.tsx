"use client";

import { Ticket } from "@phosphor-icons/react";

import { formatInteger } from "@/lib/numbers";

/** User ticket count in this giveaway (green badge). */
export function GiveawayTicketsInGiveawayChip({
  count,
  labelTemplate,
}: {
  count: number;
  labelTemplate: string;
}) {
  if (count <= 0) return null;
  return (
    <span className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold tabular-nums text-emerald-500">
      <Ticket size={14} weight="fill" className="shrink-0" aria-hidden />
      {labelTemplate.replaceAll("{count}", formatInteger(count))}
    </span>
  );
}