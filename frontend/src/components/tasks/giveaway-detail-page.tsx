"use client";

import { Clock, Gift, Ticket, Trophy, UsersThree } from "@phosphor-icons/react";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { LeaderboardMetricRow } from "@/components/home/leaderboard-metric-row";
import { GiveawayEntryBottomDock } from "@/components/tasks/giveaway-entry-bottom-dock";
import { GiveawayEntryPanel } from "@/components/tasks/giveaway-entry-panel";
import { GiveawayPrizesSectionHeader } from "@/components/tasks/giveaway-prizes-section-header";
import { GiveawayPrizeTile } from "@/components/tasks/giveaway-prize-tile";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { formatDateTimeShortMonth } from "@/lib/datetime";
import {
  formatGiveawayCompactCount,
  formatGiveawayTimeLeft,
  GIVEAWAY_TOP_PARTICIPANTS_MAX,
  isGiveawayTerminal,
  resolveGiveawayTopParticipantsCount,
  sortGiveawayWinnersByDrawOrder,
  type GiveawayWinner,
} from "@/lib/giveaways";
import { useGiveawayEnter } from "@/lib/hooks/use-giveaway-enter";
import { useGiveawayDetail } from "@/lib/hooks/use-giveaway-detail";
import { useGiveawayTickets } from "@/lib/hooks/use-giveaway-tickets";
import { dictionaries } from "@/lib/i18n";
import { formatInteger } from "@/lib/numbers";

const PRIZE_PREVIEW_COUNT = 9;
const PARTICIPANT_PREVIEW_COUNT = 10;

function GiveawayWinnerPrizeThumb({ winner }: { winner: GiveawayWinner }) {
  const preview = winner.prize_preview_url || winner.prize_thumb_url;
  const thumb =
    winner.prize_thumb_url && winner.prize_thumb_url !== preview ? winner.prize_thumb_url : undefined;

  return (
    <div
      className={cn(
        "relative size-[46.4px] shrink-0 overflow-hidden rounded-[10px]",
        "border border-border/55 bg-surface",
      )}
      aria-hidden
    >
      {preview ? (
        <CatalogMediaImage
          src={preview}
          fallbackSrc={thumb}
          alt=""
          variant="gift"
          fit="contain"
          className="absolute inset-0 h-full w-full p-1"
          imgClassName="h-full w-full object-contain"
          sizes="46px"
          loading="lazy"
          reveal={false}
          surface={false}
          fallback={<Gift size={18} weight="fill" className="text-muted-foreground" aria-hidden />}
        />
      ) : (
        <div className="flex h-full w-full items-center justify-center p-1">
          <Gift size={18} weight="fill" className="text-muted-foreground" aria-hidden />
        </div>
      )}
    </div>
  );
}

function StatColumn({
  icon,
  value,
  label,
  valueClassName,
}: {
  icon: ReactNode;
  value: ReactNode;
  label: string;
  valueClassName?: string;
}) {
  return (
    <div className="flex min-w-0 flex-1 flex-col items-center justify-center gap-1 px-1 py-3 text-center">
      <div className="shrink-0">{icon}</div>
      <p className={cn("text-sm font-semibold tabular-nums text-foreground", valueClassName)}>{value}</p>
      <p className="text-[9px] font-semibold uppercase tracking-wide text-muted-foreground">{label}</p>
    </div>
  );
}

function SectionShowAllButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex h-11 w-full items-center justify-center rounded-full bg-surface-elevated px-4",
        "text-sm font-semibold text-foreground transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      {label}
    </button>
  );
}

export function GiveawayDetailPage({ giveawayId }: { giveawayId: string }) {
  const router = useLocalizedRouter();
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const detailQuery = useGiveawayDetail(giveawayId, Boolean(user));
  const ticketsQuery = useGiveawayTickets(Boolean(user));
  const { enter, submitting } = useGiveawayEnter(giveawayId);
  const detail = detailQuery.data;
  const terminal = isGiveawayTerminal(detail?.status);
  const cancelled = detail?.status === "cancelled";
  const drawingPending = Boolean(detail?.drawing_pending);
  const entryOpen = Boolean(detail && detail.entry_open !== false && !terminal && !drawingPending);

  const [ticketCount, setTicketCount] = useState(1);
  const [showAllPrizes, setShowAllPrizes] = useState(false);
  const [showAllParticipants, setShowAllParticipants] = useState(false);
  const [timeLeft, setTimeLeft] = useState("");

  const minTickets = detail?.min_tickets_per_entry ?? 1;
  const availableTickets = ticketsQuery.data?.available ?? 0;
  const cannotAffordMin = availableTickets < minTickets;
  const insufficient = cannotAffordMin || ticketCount > availableTickets;

  const yourTicketsInGiveaway = detail?.your_tickets ?? 0;

  const entryLabels = useMemo(
    () => ({
      giveawaysYourBalance: t.giveawaysYourBalance,
      giveawaysTicketQuantity: t.quantity,
      giveawaysEnter: t.giveawaysEnter,
      giveawaysOneTicketOneChance: t.giveawaysOneTicketOneChance,
      giveawaysTicketsInGiveaway: t.giveawaysTicketsInGiveaway,
    }),
    [t],
  );

  const handleEnter = async () => {
    if (insufficient || submitting) return;
    const ok = await enter(ticketCount);
    if (ok) {
      await Promise.all([
        detailQuery.reload({ silent: true }),
        ticketsQuery.reload({ silent: true }),
      ]);
    }
  };

  useEffect(() => {
    if (!detail || terminal || drawingPending) return;
    const tick = () => setTimeLeft(formatGiveawayTimeLeft(detail.ends_at, locale));
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [terminal, detail, drawingPending, locale]);

  useEffect(() => {
    setTicketCount(minTickets);
  }, [minTickets, giveawayId]);

  useEffect(() => {
    if (cannotAffordMin) {
      setTicketCount(minTickets);
      return;
    }
    setTicketCount((n) => Math.min(Math.max(n, minTickets), availableTickets));
  }, [availableTickets, minTickets, cannotAffordMin]);

  useEffect(() => {
    setShowAllPrizes(false);
    setShowAllParticipants(false);
  }, [giveawayId]);

  const visiblePrizes = useMemo(() => {
    if (!detail) return [];
    const list = detail.prizes;
    if (showAllPrizes) return list;
    return list.slice(0, PRIZE_PREVIEW_COUNT);
  }, [detail, showAllPrizes]);

  const topParticipantsCount = useMemo(() => {
    if (!detail) return 0;
    return resolveGiveawayTopParticipantsCount(detail);
  }, [detail]);

  const visibleParticipants = useMemo(() => {
    if (!detail) return [];
    const list = detail.top_participants.slice(0, GIVEAWAY_TOP_PARTICIPANTS_MAX);
    const limit = showAllParticipants ? topParticipantsCount : PARTICIPANT_PREVIEW_COUNT;
    return list.slice(0, limit);
  }, [detail, showAllParticipants, topParticipantsCount]);

  const winnersByDrawOrder = useMemo(() => {
    const rows = detail?.winners;
    if (!rows?.length) return [];
    return sortGiveawayWinnersByDrawOrder(rows);
  }, [detail?.winners]);

  if (detailQuery.loading && !detail) {
    return (
      <PageContainer className="flex flex-col gap-3">
        <Skeleton className="h-24 w-full rounded-[16px]" />
        <Skeleton className="h-20 w-full rounded-[16px]" />
        <Skeleton className="h-52 w-full rounded-[16px]" />
        <Skeleton className="h-72 w-full rounded-[16px]" />
      </PageContainer>
    );
  }

  if (!detail) {
    return (
      <PageContainer className="flex flex-col gap-3 py-8 text-center text-sm text-muted-foreground">
        <p>{t.tasksEmptyGiveaways}</p>
        <button
          type="button"
          className="text-primary underline"
          onClick={() => router.push("/tasks/giveaways")}
        >
          {t.tasksTabGiveaways}
        </button>
      </PageContainer>
    );
  }

  const completedAtLabel = formatDateTimeShortMonth(detail.ends_at, locale, user?.timezone);

  return (
    <PageContainer className="flex flex-col gap-3 pb-6">
      <div className="flex overflow-hidden rounded-[16px] bg-surface">
        <StatColumn
          icon={<UsersThree size={20} weight="regular" className="text-emerald-500" aria-hidden />}
          value={formatInteger(detail.participant_count)}
          label={t.giveawaysDetailParticipants}
        />
        <div className="my-3 w-px shrink-0 self-stretch bg-border/60" aria-hidden />
        <StatColumn
          icon={<Gift size={20} weight="regular" className="text-primary" aria-hidden />}
          value={formatInteger(detail.prize_count)}
          label={t.giveawaysDetailPrizes}
        />
        <div className="my-3 w-px shrink-0 self-stretch bg-border/60" aria-hidden />
        <StatColumn
          icon={<Clock size={20} weight="regular" className="text-amber-400" aria-hidden />}
          value={
            terminal ? (
              <span className="text-xs leading-snug text-destructive">{completedAtLabel}</span>
            ) : drawingPending ? (
              <span className="text-xs leading-snug text-muted-foreground">{t.giveawaysEnded}</span>
            ) : (
              timeLeft
            )
          }
          label={
            cancelled
              ? t.giveawaysDetailCancelled
              : terminal
                ? t.giveawaysDetailCompleted
                : drawingPending
                  ? t.giveawaysDrawing
                  : t.giveawaysDetailTimeLeft
          }
          valueClassName={terminal || drawingPending ? undefined : "text-emerald-500"}
        />
      </div>

      <div className="flex items-center justify-center rounded-[16px] bg-surface px-4 py-3">
        <div className="flex items-center gap-3">
          <span
            className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 16%, transparent)" }}
          >
            <Ticket size={20} weight="fill" aria-hidden />
          </span>
          <div className="min-w-0 text-center">
            <p className="text-xl font-semibold tabular-nums tracking-tight text-foreground">
              {formatInteger(detail.ticket_pool_total)}
            </p>
            <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
              {t.giveawaysDetailTotalPool}
            </p>
          </div>
        </div>
      </div>

      {detail.status === "completed" && detail.prize_count > 0 && winnersByDrawOrder.length > 0 ? (
        <div className="rounded-[16px] bg-surface p-4">
          <div className="mb-3 flex min-w-0 items-center gap-2">
            <Trophy size={18} weight="fill" className="shrink-0 text-primary" aria-hidden />
            <div className="flex min-w-0 items-center gap-2">
              <p className="min-w-0 truncate text-sm font-semibold tracking-tight text-foreground">
                {t.giveawaysWinnersCta}
              </p>
              <span
                className="inline-flex shrink-0 items-center justify-center rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums text-primary"
                style={{ backgroundColor: "color-mix(in srgb, var(--primary) 16%, transparent)" }}
              >
                {formatInteger(detail.prize_count)}
              </span>
            </div>
          </div>
          <div className="flex flex-col gap-1.5">
            {winnersByDrawOrder.map((winner, index) => (
              <LeaderboardMetricRow
                key={winner.id}
                index={index}
                hideRank
                density="relaxed"
                name={winner.name}
                photoUrl={winner.photo_url}
                isMe={user != null && winner.user_id != null && Number(winner.user_id) === Number(user.id)}
                chipTitle={winner.prize_title}
                chipSlot={<GiveawayWinnerPrizeThumb winner={winner} />}
              />
            ))}
          </div>
        </div>
      ) : null}

      {entryOpen ? (
        <div className="hidden rounded-[16px] bg-surface p-4 lg:block">
          <GiveawayEntryPanel
            labels={entryLabels}
            availableTickets={availableTickets}
            ticketCount={ticketCount}
            minTickets={minTickets}
            insufficient={insufficient}
            ticketsInGiveaway={yourTicketsInGiveaway}
            onTicketCountChange={setTicketCount}
            onEnter={handleEnter}
            entering={submitting}
          />
        </div>
      ) : null}

      <div className="rounded-[16px] bg-surface p-4">
        <GiveawayPrizesSectionHeader
          sectionTitle={t.giveawaysPrizesSectionTitle}
          prizeCount={detail.prize_count}
          yourTickets={yourTicketsInGiveaway}
          yourTicketsLabel={t.giveawaysTicketsInGiveaway}
        />

        <div className="mt-3 grid grid-cols-3 gap-2">
          {visiblePrizes.map((prize) => (
            <GiveawayPrizeTile key={prize.id} prize={prize} />
          ))}
        </div>
        {detail.prizes.length > PRIZE_PREVIEW_COUNT && !showAllPrizes ? (
          <div className="mt-3">
            <SectionShowAllButton
              label={t.giveawaysShowMore}
              onClick={() => setShowAllPrizes(true)}
            />
          </div>
        ) : null}
      </div>

      {visibleParticipants.length > 0 ? (
        <div className="rounded-[16px] bg-surface p-4">
          <div className="mb-3 flex min-w-0 items-center gap-2">
            <UsersThree size={18} weight="fill" className="shrink-0 text-primary" aria-hidden />
            <div className="flex min-w-0 items-center gap-2">
              <p className="min-w-0 truncate text-sm font-semibold tracking-tight text-foreground">
                {t.giveawaysTopParticipants}
              </p>
              <span
                className="inline-flex shrink-0 items-center justify-center rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums text-primary"
                style={{ backgroundColor: "color-mix(in srgb, var(--primary) 16%, transparent)" }}
              >
                {formatInteger(topParticipantsCount)}
              </span>
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            {visibleParticipants.map((row) => (
              <LeaderboardMetricRow
                key={row.rank}
                index={row.rank - 1}
                density="compact"
                name={row.name}
                photoUrl={row.photo_url}
                isMe={user != null && row.user_id != null && Number(row.user_id) === Number(user.id)}
                chipValue={formatGiveawayCompactCount(row.tickets)}
                chipTitle={formatInteger(row.tickets)}
                chipIcon={
                  <Ticket size={12} weight="fill" className="shrink-0 text-primary/70" aria-hidden />
                }
              />
            ))}
          </div>
          {topParticipantsCount > PARTICIPANT_PREVIEW_COUNT && !showAllParticipants ? (
            <div className="mt-3">
              <SectionShowAllButton
                label={t.giveawaysShowMore}
                onClick={() => setShowAllParticipants(true)}
              />
            </div>
          ) : null}
        </div>
      ) : null}

      <GiveawayEntryBottomDock
        active={entryOpen}
        labels={entryLabels}
        availableTickets={availableTickets}
        ticketCount={ticketCount}
        minTickets={minTickets}
        insufficient={insufficient}
            ticketsInGiveaway={yourTicketsInGiveaway}
        onTicketCountChange={setTicketCount}
        onEnter={handleEnter}
        entering={submitting}
      />
    </PageContainer>
  );
}