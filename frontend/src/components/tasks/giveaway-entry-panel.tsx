"use client";

import { Minus, Plus, Ticket } from "@phosphor-icons/react";

import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/cn";
import { formatInteger } from "@/lib/numbers";

export type GiveawayEntryPanelLabels = {
  giveawaysYourBalance: string;
  giveawaysEnter: string;
  giveawaysOneTicketOneChance: string;
  /** `{count}` replaced with ticket count in this giveaway. */
  giveawaysTicketsInGiveaway?: string;
};

type Props = {
  labels: GiveawayEntryPanelLabels;
  availableTickets: number;
  ticketCount: number;
  minTickets: number;
  insufficient: boolean;
  onDecrement: () => void;
  onIncrement: () => void;
  onEnter?: () => void;
  entering?: boolean;
  /** Disable + when count reaches available ticket balance. */
  incrementDisabled?: boolean;
  ticketsInGiveaway?: number;
  className?: string;
};

export function GiveawayEntryPanel({
  labels,
  availableTickets,
  ticketCount,
  minTickets,
  insufficient,
  onDecrement,
  onIncrement,
  onEnter,
  entering = false,
  incrementDisabled = false,
  ticketsInGiveaway = 0,
  className,
}: Props) {
  const stepperLocked = availableTickets < minTickets;
  const quantityUnavailable = stepperLocked || entering;
  const displayCount = stepperLocked ? minTickets : ticketCount;
  const minusDisabled = quantityUnavailable || ticketCount <= minTickets;
  const plusDisabled = quantityUnavailable || incrementDisabled;

  return (
    <div className={cn("flex flex-col gap-4", className)}>
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <p className="shrink-0 text-xs font-semibold text-muted-foreground">{labels.giveawaysYourBalance}</p>
          <span className="inline-flex shrink-0 items-center gap-1 text-base font-semibold tracking-tight tabular-nums text-foreground">
            <Ticket size={18} weight="fill" className="text-primary" aria-hidden />
            {formatInteger(availableTickets)}
          </span>
        </div>
        {ticketsInGiveaway > 0 && labels.giveawaysTicketsInGiveaway ? (
          <p className="inline-flex min-w-0 shrink items-center justify-end gap-1 text-right text-[11px] font-semibold tabular-nums text-emerald-500">
            <Ticket size={14} weight="fill" className="shrink-0" aria-hidden />
            {labels.giveawaysTicketsInGiveaway.replaceAll("{count}", formatInteger(ticketsInGiveaway))}
          </p>
        ) : (
          <p className="min-w-0 shrink text-right text-[11px] text-muted-foreground">
            {labels.giveawaysOneTicketOneChance}
          </p>
        )}
      </div>

      <div className="flex w-full items-center gap-2">
        <div
          className={cn(
            "flex min-w-0 flex-1 items-center gap-2 transition-opacity",
            quantityUnavailable && "pointer-events-none",
            entering && "opacity-60",
            stepperLocked && !entering && "opacity-40",
          )}
        >
          <button
            type="button"
            aria-label="-"
            disabled={minusDisabled}
            onClick={onDecrement}
            className={cn(
              "flex h-11 w-10 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-foreground transition",
              "disabled:opacity-40",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            <Minus size={18} weight="bold" />
          </button>
          <div
            className={cn(
              "flex h-11 min-w-0 flex-1 items-center justify-center rounded-[12px] bg-surface-elevated px-2 text-center",
              "shadow-[0_0_0_1px_color-mix(in_srgb,var(--border)_50%,transparent)]",
            )}
          >
            <p className="text-xl font-semibold tabular-nums text-foreground">{displayCount}</p>
          </div>
          <button
            type="button"
            aria-label="+"
            disabled={plusDisabled}
            onClick={onIncrement}
            className={cn(
              "flex h-11 w-10 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-foreground transition",
              "disabled:opacity-40",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            <Plus size={18} weight="bold" />
          </button>
        </div>
        <button
          type="button"
          disabled={insufficient || entering || !onEnter}
          aria-busy={entering || undefined}
          onClick={onEnter}
          className={cn(
            "flex h-11 min-w-0 flex-1 items-center justify-center gap-1.5 rounded-full px-3",
            "bg-primary text-sm font-semibold text-primary-foreground transition",
            "disabled:pointer-events-none disabled:opacity-60",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          {entering ? (
            <Spinner size={18} className="text-current" label={labels.giveawaysEnter} />
          ) : (
            <>
              <Ticket size={16} weight="fill" className="shrink-0" aria-hidden />
              <span className="min-w-0 truncate">{labels.giveawaysEnter}</span>
            </>
          )}
        </button>
      </div>
    </div>
  );
}