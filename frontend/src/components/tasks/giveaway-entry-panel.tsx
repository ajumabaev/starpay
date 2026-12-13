"use client";

import { Minus, Plus, Ticket } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/cn";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";

export type GiveawayEntryPanelLabels = {
  giveawaysYourBalance: string;
  /** Accessible name for the ticket quantity field. */
  giveawaysTicketQuantity?: string;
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
  onTicketCountChange: (count: number) => void;
  onEnter?: () => void;
  entering?: boolean;
  ticketsInGiveaway?: number;
  className?: string;
};

function clampTicketQty(n: number, min: number, max: number): number {
  return Math.min(Math.max(Math.floor(n), min), max);
}

export function GiveawayEntryPanel({
  labels,
  availableTickets,
  ticketCount,
  minTickets,
  insufficient,
  onTicketCountChange,
  onEnter,
  entering = false,
  ticketsInGiveaway = 0,
  className,
}: Props) {
  const stepperLocked = availableTickets < minTickets;
  const quantityUnavailable = stepperLocked || entering;
  const maxTickets = stepperLocked ? minTickets : Math.max(minTickets, availableTickets);
  const displayCount = stepperLocked ? minTickets : ticketCount;

  const [qtyEditing, setQtyEditing] = useState(false);
  const [qtyDraft, setQtyDraft] = useState("");
  const qtyAnchorRef = useRef(displayCount);

  const draftDigits = qtyEditing ? stripGrouping(qtyDraft) : "";
  const draftEmpty = qtyEditing && draftDigits.length === 0;

  let stepBase = displayCount;
  if (qtyEditing) {
    if (!draftEmpty) {
      const n = Number(draftDigits);
      if (Number.isFinite(n) && n >= minTickets && n <= maxTickets) {
        stepBase = Math.floor(n);
      } else {
        stepBase = qtyAnchorRef.current;
      }
    } else {
      stepBase = qtyAnchorRef.current;
    }
  }

  const minusDisabled =
    quantityUnavailable || draftEmpty || stepBase <= minTickets;
  const plusDisabled =
    quantityUnavailable || draftEmpty || stepBase >= maxTickets;

  useEffect(() => {
    if (qtyEditing) return;
    qtyAnchorRef.current = displayCount;
    setQtyDraft("");
  }, [qtyEditing, displayCount]);

  const pushTicketCount = useCallback(
    (next: number) => {
      const clamped = clampTicketQty(next, minTickets, maxTickets);
      qtyAnchorRef.current = clamped;
      if (clamped !== ticketCount) {
        onTicketCountChange(clamped);
      }
      return clamped;
    },
    [minTickets, maxTickets, onTicketCountChange, ticketCount],
  );

  const stepTicketCount = useCallback(
    (delta: number) => {
      const next = pushTicketCount(stepBase + delta);
      if (qtyEditing) {
        setQtyDraft(formatInteger(next));
      }
    },
    [pushTicketCount, qtyEditing, stepBase],
  );

  const commitQtyDraft = useCallback(() => {
    const trimmed = stripGrouping(qtyDraft).trim();
    if (!trimmed) {
      pushTicketCount(minTickets);
    } else {
      const parsed = Number(trimmed);
      pushTicketCount(Number.isFinite(parsed) ? parsed : minTickets);
    }
    setQtyEditing(false);
    setQtyDraft("");
  }, [minTickets, pushTicketCount, qtyDraft]);

  const onQtyFocus = useCallback(() => {
    if (quantityUnavailable) return;
    const start = displayCount;
    qtyAnchorRef.current = start;
    setQtyDraft(formatInteger(start));
    setQtyEditing(true);
  }, [displayCount, quantityUnavailable]);

  const onQtyChange = useCallback(
    (raw: string) => {
      const next = coerceTicketQtyDraft(raw, minTickets, maxTickets);
      if (next === null) return;
      setQtyDraft(next);
      const digits = stripGrouping(next);
      if (!digits) return;
      const n = Number(digits);
      if (Number.isFinite(n) && n >= minTickets && n <= maxTickets) {
        pushTicketCount(n);
      }
    },
    [maxTickets, minTickets, pushTicketCount],
  );

  const qtyInputValue = qtyEditing ? qtyDraft : formatInteger(displayCount);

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
            "flex min-w-0 flex-1 items-center gap-2",
            quantityUnavailable && "pointer-events-none",
            entering && "opacity-60",
            stepperLocked && !entering && "opacity-40",
          )}
        >
          <button
            type="button"
            aria-label="-"
            disabled={minusDisabled}
            onClick={() => stepTicketCount(-1)}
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
            <input
              type="text"
              inputMode="numeric"
              autoComplete="off"
              aria-label={labels.giveawaysTicketQuantity || labels.giveawaysEnter}
              disabled={quantityUnavailable}
              value={qtyInputValue}
              onFocus={onQtyFocus}
              onChange={(e) => onQtyChange(e.target.value)}
              onBlur={() => {
                if (qtyEditing) commitQtyDraft();
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  commitQtyDraft();
                  (e.target as HTMLInputElement).blur();
                }
              }}
              className={cn(
                "w-full min-w-0 bg-transparent p-0 text-center text-xl font-semibold tabular-nums text-foreground",
                "outline-none ring-0 focus:outline-none focus:ring-0",
                quantityUnavailable && "cursor-not-allowed",
              )}
            />
          </div>
          <button
            type="button"
            aria-label="+"
            disabled={plusDisabled}
            onClick={() => stepTicketCount(1)}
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

/**
 * Integer qty field: allow empty while editing; block values &gt; max and values below min
 * (unless digits are still a prefix of something in [min, max]). Returns null = reject keystroke.
 */
function coerceTicketQtyDraft(raw: string, min: number, max: number): string | null {
  const formatted = applyIntegerInput(raw);
  const digits = stripGrouping(formatted);
  if (!digits) return "";
  const n = Number(digits);
  if (!Number.isFinite(n)) return null;
  if (min >= 1 && n === 0) return null;
  if (n > max) return null;
  if (n >= min) return formatted;
  if (ticketQtyPrefixMayReachRange(digits, min, max)) return formatted;
  return null;
}

function ticketQtyPrefixMayReachRange(digits: string, min: number, max: number): boolean {
  const maxLen = String(max).length;
  const padEnd = maxLen - digits.length;
  if (padEnd < 0) return false;
  for (let pad = 0; pad <= padEnd; pad += 1) {
    const lo = Number(digits + "0".repeat(pad));
    const hi = Number(digits + "9".repeat(pad));
    if (hi >= min && lo <= max) return true;
  }
  return false;
}