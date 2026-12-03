"use client";

import { ChartLine, Trophy } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/cn";
import { ORDER_STATUS_CHANGED } from "@/lib/domain-sync";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries } from "@/lib/i18n";

export type LeaderboardPeriod = "daily" | "weekly" | "monthly";

export type LeaderboardEntry = {
  user_id: number;
  name: string;
  total_spent: string;
};

export type LeaderboardsPayload = {
  daily: LeaderboardEntry[];
  weekly: LeaderboardEntry[];
  monthly: LeaderboardEntry[];
  periods?: Record<LeaderboardPeriod, { starts_at: string; ends_at: string }>;
};

const PERIODS: LeaderboardPeriod[] = ["daily", "weekly", "monthly"];
/** Reveal page size — matches tasks/referral progressive feel; API may return more. */
const REVEAL_PAGE = 5;

export function HomeLeaderboardCard({
  onReadyChange,
}: {
  onReadyChange?: (ready: boolean) => void;
}) {
  const { locale, user, publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const t = dictionaries[locale];
  const [period, setPeriod] = useState<LeaderboardPeriod>("daily");
  const [visibleCount, setVisibleCount] = useState(REVEAL_PAGE);
  const sentinelRef = useRef<HTMLDivElement | null>(null);

  const fetcher = useCallback(() => apiFetch<LeaderboardsPayload>("/leaderboards"), []);
  const { data, loading, reload } = useCachedQuery<LeaderboardsPayload>("home:leaderboards", fetcher, {
    staleMs: 120_000,
  });
  useDomainEventReload([ORDER_STATUS_CHANGED], reload, { invalidatePrefix: "home:leaderboards" });

  const entries = useMemo(() => data?.[period] ?? [], [data, period]);
  const busy = loading && !data;

  useEffect(() => {
    onReadyChange?.(!busy);
  }, [busy, onReadyChange]);

  useEffect(() => {
    setVisibleCount(REVEAL_PAGE);
  }, [period, data]);

  const visible = entries.slice(0, visibleCount);
  const hasMore = visibleCount < entries.length;

  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || !hasMore) return;
    const obs = new IntersectionObserver(
      (rows) => {
        if (rows.some((e) => e.isIntersecting)) {
          setVisibleCount((n) => Math.min(n + REVEAL_PAGE, entries.length));
        }
      },
      { rootMargin: "240px" },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [hasMore, entries.length, visible.length]);

  const periodLabels: Record<LeaderboardPeriod, string> = {
    daily: t.leaderboardDaily,
    weekly: t.leaderboardWeekly,
    monthly: t.leaderboardMonthly,
  };

  return (
    <section className="rounded-[16px] bg-surface p-4">
      <div className="flex items-center gap-3">
        <span
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
          aria-hidden
        >
          <ChartLine size={22} weight="bold" />
        </span>
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-foreground">{t.leaderboardTitle}</p>
          <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{t.leaderboardSubtitle}</p>
        </div>
      </div>

      <div
        className="mt-3 flex gap-1 rounded-full bg-surface-elevated p-1"
        role="tablist"
        aria-label={t.leaderboardTitle}
      >
        {PERIODS.map((id) => {
          const active = id === period;
          return (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setPeriod(id)}
              className={cn(
                "flex h-10 flex-1 items-center justify-center rounded-full px-2",
                "text-center text-xs font-semibold transition",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                active
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {periodLabels[id]}
            </button>
          );
        })}
      </div>

      <div className="relative mt-3 flex flex-col gap-1.5">
        {busy ? (
          <>
            <Skeleton className="h-12 w-full rounded-full" />
            <Skeleton className="h-12 w-full rounded-full" />
            <Skeleton className="h-12 w-full rounded-full" />
          </>
        ) : entries.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 px-4 py-10">
            <span
              className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
              style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
              aria-hidden
            >
              <Trophy size={34} weight="bold" />
            </span>
            <p className="text-center text-sm text-muted-foreground">{t.leaderboardEmpty}</p>
          </div>
        ) : (
          <>
            {visible.map((entry, index) => {
              const isMe = user != null && Number(entry.user_id) === Number(user.id);
              return (
                <div
                  key={`${entry.user_id}-${index}`}
                  className={cn(
                    "flex h-12 items-center gap-3 rounded-full px-3",
                    isMe ? "bg-primary text-primary-foreground" : "bg-surface-elevated text-foreground",
                  )}
                >
                  <span
                    className={cn(
                      "w-6 shrink-0 text-center text-xs font-semibold tabular-nums",
                      isMe ? "text-primary-foreground/80" : "text-muted-foreground",
                    )}
                  >
                    {index + 1}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-sm font-medium">{entry.name}</span>
                  <span className="shrink-0 text-sm font-semibold tabular-nums">
                    {formatUzsAsDisplay(entry.total_spent, currencyId, publicConfig, locale)}
                  </span>
                </div>
              );
            })}
            <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
          </>
        )}
      </div>
    </section>
  );
}
