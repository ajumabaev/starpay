"use client";

import { Clock, Gift, Ticket, Trophy } from "@phosphor-icons/react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { GiveawayPrizeTile } from "@/components/tasks/giveaway-prize-tile";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { formatDateTimeShortMonth } from "@/lib/datetime";
import { formatGiveawayTimeLeft, type GiveawayListItem } from "@/lib/giveaways";
import { formatInteger } from "@/lib/numbers";

type GiveawayCardProps = {
  item: GiveawayListItem;
  t: Record<string, string>;
  onOpen?: (id: string) => void;
};

export function GiveawayCard({ item, t, onOpen }: GiveawayCardProps) {
  const router = useLocalizedRouter();
  const { locale, user } = useAuth();
  const [timeLeft, setTimeLeft] = useState(() => formatGiveawayTimeLeft(item.ends_at, locale));
  const completed = item.status === "completed";
  const drawingPending = Boolean(item.drawing_pending);
  const completedAtLabel = formatDateTimeShortMonth(item.ends_at, locale, user?.timezone);

  useEffect(() => {
    if (completed) return;
    const tick = () => setTimeLeft(formatGiveawayTimeLeft(item.ends_at, locale));
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [completed, item.ends_at, locale]);

  const prizes = item.prizes_preview.slice(0, 3);

  return (
    <article className="rounded-[14px] bg-surface-elevated p-3">
      <div className="flex min-w-0 items-center gap-2">
        <Gift size={18} weight="fill" className="shrink-0 text-primary" aria-hidden />
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <p className="min-w-0 truncate text-sm font-semibold tracking-tight text-foreground">
            {item.title?.trim() || t.giveawaysAllPrizes}
          </p>
          <span
            className="inline-flex shrink-0 items-center justify-center rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 16%, transparent)" }}
          >
            {formatInteger(item.prize_count)}
          </span>
        </div>
      </div>

      <div className="mt-3 grid grid-cols-3 gap-2">
        {prizes.map((prize) => (
          <GiveawayPrizeTile key={prize.id} prize={prize} />
        ))}
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <div className="flex flex-col items-center justify-center rounded-[12px] bg-surface px-2 py-2.5 text-center">
          <div className="flex items-center justify-center gap-1.5">
            <Ticket size={18} weight="fill" className="shrink-0 text-primary" aria-hidden />
            <p className="text-[10px] font-medium text-muted-foreground">{t.giveawaysTicketPool}</p>
          </div>
          <p className="mt-1 text-sm font-semibold tabular-nums text-foreground">
            {formatInteger(item.ticket_pool_total)}
          </p>
        </div>
        <div className="flex flex-col items-center justify-center rounded-[12px] bg-surface px-2 py-2.5 text-center">
          {completed ? (
            <>
              <div className="flex items-center justify-center gap-1.5">
                <Clock size={18} weight="regular" className="shrink-0 text-[#E8B923]" aria-hidden />
                <p className="text-[10px] font-medium text-muted-foreground">{t.giveawaysDrawCompleted}</p>
              </div>
              <p className="mt-1 text-sm font-semibold tabular-nums text-destructive">{completedAtLabel}</p>
            </>
          ) : drawingPending ? (
            <>
              <div className="flex items-center justify-center gap-1.5">
                <Clock size={18} weight="regular" className="shrink-0 text-[#E8B923]" aria-hidden />
                <p className="text-[10px] font-medium text-muted-foreground">{t.giveawaysDrawing}</p>
              </div>
              <p className="mt-1 text-sm font-semibold tabular-nums text-muted-foreground">{t.giveawaysEnded}</p>
            </>
          ) : (
            <>
              <div className="flex items-center justify-center gap-1.5">
                <Clock size={18} weight="regular" className="shrink-0 text-[#E8B923]" aria-hidden />
                <p className="text-[10px] font-medium text-muted-foreground">{t.giveawaysTimeLeft}</p>
              </div>
              <p className="mt-1 text-sm font-semibold tabular-nums text-foreground">{timeLeft}</p>
            </>
          )}
        </div>
      </div>

      <button
        type="button"
        className={cn(
          "mt-3 flex h-11 w-full items-center justify-center gap-2 rounded-full px-4",
          "bg-primary text-sm font-semibold text-primary-foreground",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
        onClick={() => {
          if (onOpen) onOpen(item.id);
          else router.push(`/tasks/giveaways/${encodeURIComponent(item.id)}`);
        }}
      >
        {completed ? (
          <>
            <Trophy size={18} weight="bold" aria-hidden />
            {t.giveawaysWinnersCta}
          </>
        ) : (
          t.giveawaysOpenCta
        )}
      </button>
    </article>
  );
}