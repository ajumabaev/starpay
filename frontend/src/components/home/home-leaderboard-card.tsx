"use client";

import { ArrowClockwise, ChartLine, Clock, Question, Trophy, UsersThree } from "@phosphor-icons/react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { LeaderboardHelpSheet } from "@/components/home/leaderboard-help-sheet";
import { CrownIcon } from "@/components/icons/crown-icon";
import { StarsMark } from "@/components/icons/stars-mark";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { UserAvatar } from "@/components/ui/user-avatar";
import {
  resolveLeaderboardAvatarFallback,
  resolveLeaderboardAvatarUrl,
} from "@/lib/design-avatar";
import { warmImageUrls } from "@/lib/warm-media";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/cn";
import { LEADERBOARD_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { isQueryCacheFresh } from "@/lib/query-cache";
import { getCurrencyShortLabel } from "@/lib/currency-labels";
import { convertUzsToDisplay, formatUzsAsDisplay, type FxDisplayRates } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries, type Locale } from "@/lib/i18n";
import type { AppCurrencyId } from "@/lib/i18n/locale";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { formatInteger } from "@/lib/numbers";

export type LeaderboardPeriod = "daily" | "weekly" | "monthly";

export type LeaderboardEntry = {
  user_id: number;
  name: string;
  total_spent: string;
  photo_url?: string | null;
  /** Contest prize label for this place (e.g. "+1"); empty/null = no prize. */
  prize_label?: string | null;
  /** Optional gift/NFT cover URL when the prize is an item, not stars. */
  prize_image_url?: string | null;
  /** Slot kind: stars | gift | nft | premium — controls chip icon (stars mark only for stars). */
  prize_kind?: string | null;
};

export type LeaderboardCycleBounds = {
  starts_at: string;
  ends_at: string;
  /** IANA TZ for this cycle (viewer TZ for periodic, Asia/Tashkent for prize). */
  timezone?: string;
  /** Authoritative ms left at ``server_now`` — FE only ticks down from this. */
  remaining_ms?: number;
};

export type LeaderboardPrize = LeaderboardCycleBounds & {
  week_key?: string;
  entries: LeaderboardEntry[];
};

export type LeaderboardsPayload = {
  /** `prize` = contest window, no day/week/month tabs. `periodic` = classic top buyers. */
  mode: "periodic" | "prize";
  /** Backend clock when this payload was built (ISO UTC). */
  server_now?: string;
  daily: LeaderboardEntry[];
  weekly: LeaderboardEntry[];
  monthly: LeaderboardEntry[];
  periods?: Record<LeaderboardPeriod, LeaderboardCycleBounds>;
  prize: LeaderboardPrize | null;
};

const PERIODS: LeaderboardPeriod[] = ["daily", "weekly", "monthly"];
/** Reveal page size — progressive list; API returns up to LEADERBOARD_MAX. */
const REVEAL_PAGE = 10;
/** Must match backend `LEADERBOARD_LIMIT`. */
export const LEADERBOARD_MAX = 100;
/**
 * Prize contest week is always Asia/Tashkent on backend (`PRIZE_TZ`).
 * Frontend must never substitute viewer/device TZ for this countdown.
 */
export const PRIZE_LEADERBOARD_TIMEZONE = "Asia/Tashkent";

/** Authoritative ms left for a cycle payload (prize or periodic). */
function cycleRemainingFromBounds(
  bounds: LeaderboardCycleBounds | null | undefined,
  serverNow: string | null | undefined,
): number | null {
  if (!bounds) return null;
  const raw = bounds.remaining_ms;
  if (typeof raw === "number" && Number.isFinite(raw)) return Math.max(0, raw);
  const end = Date.parse(bounds.ends_at);
  const now = Date.parse(serverNow || "") || Date.now();
  if (Number.isFinite(end)) return Math.max(0, end - now);
  return null;
}

/**
 * Shared header + row columns — same track sizes on every row (separate grids).
 * Plain (no-prize) drops the middle prize column.
 */
const ROW_GRID_PRIZE =
  "grid grid-cols-[minmax(0,1fr)_64px_64px] items-center gap-3";
const ROW_GRID_PLAIN =
  "grid grid-cols-[minmax(0,1fr)_64px] items-center gap-3";

const LEADERBOARD_TITLE_MAX_PX = {
  /** Column header — default text-sm (14px). */
  sm: 14,
  /** Card title — default text-base (16px). */
  base: 16,
} as const;

const LEADERBOARD_TITLE_MIN_PX = 12;

function leaderboardTitleFontSteps(maxPx: number): number[] {
  const steps: number[] = [];
  for (let px = maxPx; px >= LEADERBOARD_TITLE_MIN_PX; px -= 1) {
    steps.push(px);
  }
  return steps;
}

/** Single-line title: intrinsic width; font steps down to 12px when space is tight. */
function LeaderboardFitTitle({
  text,
  size = "sm",
  layout = "row",
  className,
}: {
  text: string;
  size?: keyof typeof LEADERBOARD_TITLE_MAX_PX;
  /** `row` = horizontal chip (trophy + refresh); `column` = full width of a stacked header. */
  layout?: "row" | "column";
  className?: string;
}) {
  const containerRef = useRef<HTMLSpanElement>(null);
  const maxPx = LEADERBOARD_TITLE_MAX_PX[size];
  const [fontPx, setFontPx] = useState<number>(maxPx);

  const measure = useCallback(() => {
    const wrap = containerRef.current;
    if (!wrap) return;
    const parent = wrap.parentElement;
    if (!parent) return;

    let available: number;
    if (layout === "column") {
      available = parent.clientWidth;
    } else {
      const style = getComputedStyle(parent);
      const gap = Number.parseFloat(style.columnGap || style.gap) || 0;
      let reserved = 0;
      for (const child of parent.children) {
        if (child === wrap) continue;
        reserved += (child as HTMLElement).getBoundingClientRect().width;
      }
      const gaps = gap * Math.max(0, parent.childElementCount - 1);
      available = Math.max(0, parent.clientWidth - reserved - gaps);
    }

    const steps = leaderboardTitleFontSteps(maxPx);
    for (const px of steps) {
      wrap.style.fontSize = `${px}px`;
      if (wrap.scrollWidth <= available + 0.5) {
        setFontPx(px);
        return;
      }
    }
    setFontPx(LEADERBOARD_TITLE_MIN_PX);
  }, [layout, maxPx]);

  useLayoutEffect(() => {
    measure();
  }, [text, measure]);

  useEffect(() => {
    const parent = containerRef.current?.parentElement;
    if (!parent) return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(parent);
    return () => ro.disconnect();
  }, [measure]);

  return (
    <span
      ref={containerRef}
      className={cn(
        "min-w-0 shrink whitespace-nowrap font-semibold leading-tight text-foreground",
        className,
      )}
      style={{ fontSize: fontPx }}
    >
      {text}
    </span>
  );
}

/**
 * Prize / rank chips.
 * Mobile (no outer list box): elevated on surface rows.
 * Desktop (`lg:` list panel is surface): recessed surface so chips don’t blend with elevated rows.
 */
const CHIP_BG =
  "rounded-full bg-surface-elevated text-foreground lg:bg-surface";

/** Non-medal rank badge — same nest rule as CHIP_BG. */
const RANK_BADGE_BG = "bg-surface-elevated text-foreground lg:bg-surface";

/** Non-medal / non-me row fill — elevated inside the desktop list panel. */
const ROW_BG = "bg-surface text-foreground lg:bg-surface-elevated";

/** Viewer row outside top-3 — light primary wash + rim (not full `bg-primary`). */
const ME_ROW_CLASS = cn(
  "bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface))] text-foreground",
  "lg:bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface-elevated))]",
  "shadow-[0_0_0_1px_color-mix(in_srgb,var(--primary)_24%,transparent)]",
);

/**
 * Top-3 — gold / silver / bronze wash + rim; metallic gradients in dark, warm tints in light.
 */
const MEDAL_ROW_CLASS = [
  "shadow-[0_0_0_1px_rgba(212,175,55,0.42)] light:bg-[linear-gradient(105deg,#FFF6E0_0%,#F8EDD0_42%,#EFE3C4_100%)] dark:bg-[linear-gradient(105deg,#6B5420_0%,#3F3418_42%,#2A2414_100%)]",
  "shadow-[0_0_0_1px_rgba(168,174,184,0.38)] light:bg-[linear-gradient(105deg,#F2F4F8_0%,#E6EAEF_42%,#DADFE8_100%)] dark:bg-[linear-gradient(105deg,#555B68_0%,#3A3E48_42%,#2A2C32_100%)]",
  "shadow-[0_0_0_1px_rgba(224,154,74,0.4)] light:bg-[linear-gradient(105deg,#FBF0E4_0%,#F0E0D0_42%,#E6D2BC_100%)] dark:bg-[linear-gradient(105deg,#6A4020_0%,#3F2A18_42%,#2A1E14_100%)]",
] as const;

const MEDAL_BADGE_CLASS = [
  "bg-[linear-gradient(145deg,#FFE58F_0%,#F9A42F_48%,#E8940F_100%)] text-foreground",
  "bg-[linear-gradient(145deg,#B8BEC8_0%,#8B929E_52%,#6E7582_100%)] text-foreground",
  "bg-[linear-gradient(145deg,#F6C08A_0%,#E09A4A_48%,#C87828_100%)] text-foreground",
] as const;

/** Compact amount for the fixed 64×41.6 chip: short number + currency text (USD / …). */
function formatLeaderboardChipAmount(
  amountUzs: string,
  currency: AppCurrencyId,
  rates: FxDisplayRates | null | undefined,
  locale: Locale,
): { value: string; currencyLabel: string } {
  const currencyLabel = getCurrencyShortLabel(locale, currency);
  const n = convertUzsToDisplay(amountUzs, currency, rates);
  if (!Number.isFinite(n)) return { value: "—", currencyLabel };
  const abs = Math.abs(n);
  /** Truncate toward zero to 1 decimal (21.78 → "21.7"), then drop trailing ".0". */
  const compact1 = (scaled: number) => {
    const truncated = Math.trunc(scaled * 10) / 10;
    return String(truncated).replace(/\.0$/, "");
  };
  let value: string;
  if (abs >= 1_000_000) value = `${compact1(n / 1_000_000)}M`;
  else if (abs >= 1000) value = `${compact1(n / 1000)}K`;
  else if (currency === "UZS") value = String(Math.trunc(n));
  else value = abs >= 100 ? String(Math.trunc(n)) : compact1(n);
  return { value, currencyLabel };
}

/** Rank badge label — cap very large places so the chip stays readable. */
function formatRankLabel(index: number): string {
  const rank = index + 1;
  return rank > 999 ? "999+" : String(rank);
}

function formatCountdown(ms: number, template: string): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const d = Math.floor(totalSec / 86400);
  const h = Math.floor((totalSec % 86400) / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const omit = new Set<string>();
  if (d === 0) omit.add("d");
  if (h === 0) omit.add("h");
  // Template segments like "{d}д " / "{h} soat " — drop zero day/hour parts.
  const segments = template.match(/\{[dhms]\}[^{]*/g) ?? [];
  return segments
    .filter((seg) => !omit.has(seg.charAt(1)))
    .map((seg) =>
      seg
        .replace("{d}", String(d))
        .replace("{h}", String(h))
        .replace("{m}", String(m))
        .replace("{s}", String(s))
        .trim(),
    )
    .join(" ");
}

/**
 * Countdown from backend ``remaining_ms`` at payload receipt. Device clock only
 * ticks the delta — no local day/week/month bound math, no TZ sync with backend.
 * ``receivedAt`` ages the value so tab/locale remounts don't rewind the clock.
 */
function useAuthoritativeCountdown(
  remainingMs: number | null | undefined,
  receivedAt: number,
  template: string,
  onExpired?: () => void,
): string {
  const expiredRef = useRef(false);
  const baseRef = useRef<{ remaining: number; at: number } | null>(null);
  const onExpiredRef = useRef(onExpired);
  const [label, setLabel] = useState("—");

  useEffect(() => {
    onExpiredRef.current = onExpired;
  }, [onExpired]);

  useEffect(() => {
    expiredRef.current = false;
    if (remainingMs == null || !Number.isFinite(remainingMs) || receivedAt <= 0) {
      baseRef.current = null;
      setLabel("—");
      return;
    }
    const aged = Math.max(0, Math.floor(remainingMs) - (Date.now() - receivedAt));
    baseRef.current = { remaining: aged, at: Date.now() };

    const tick = () => {
      const base = baseRef.current;
      if (!base) {
        setLabel("—");
        return;
      }
      const left = Math.max(0, base.remaining - (Date.now() - base.at));
      setLabel(formatCountdown(left, template));
      if (left <= 0 && !expiredRef.current) {
        expiredRef.current = true;
        onExpiredRef.current?.();
      }
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [remainingMs, receivedAt, template]);

  return label;
}

function PrizeLeaderboardRow({
  entry,
  index,
  isMe,
  locale,
  currencyId,
  publicConfig,
  showPrize = true,
  meStoredAvatar,
  meInitDataPhoto,
  className,
}: {
  entry: LeaderboardEntry;
  index: number;
  isMe: boolean;
  /** Viewer ``/me`` avatar (R2 CDN) when initData is unavailable. */
  meStoredAvatar?: string | null;
  /** Viewer initData userpic — primary for ``isMe`` rows. */
  meInitDataPhoto?: string | null;
  locale: Locale;
  currencyId: AppCurrencyId;
  publicConfig: FxDisplayRates | null | undefined;
  /** Contest prize chip column — off for classic periodic boards. */
  showPrize?: boolean;
  className?: string;
}) {
  const prizeLabel = (entry.prize_label ?? "").trim();
  const hasPrize = Boolean(prizeLabel || entry.prize_image_url);
  const prizeKind = (entry.prize_kind ?? "").trim().toLowerCase();
  const showStarsMark = prizeKind === "" || prizeKind === "stars";
  const showPremiumMark = prizeKind === "premium";
  const prizeLabelDisplay =
    showStarsMark && prizeLabel.startsWith("+") ? prizeLabel.slice(1) : prizeLabel;
  const prizeImageSrc = ensureHttpsMediaUrl(entry.prize_image_url);
  const amountFull = formatUzsAsDisplay(entry.total_spent, currencyId, publicConfig, locale);
  const amountChip = formatLeaderboardChipAmount(entry.total_spent, currencyId, publicConfig, locale);
  const amountChipTitle = `${amountChip.value} ${amountChip.currencyLabel}`;
  const medalRow = MEDAL_ROW_CLASS[index];
  const medalBadge = MEDAL_BADGE_CLASS[index];

  return (
    <div
      role="row"
      className={cn(
        showPrize ? ROW_GRID_PRIZE : ROW_GRID_PLAIN,
        "rounded-full px-3 py-2 text-foreground",
        medalRow ??
          cn(
            isMe
              ? ME_ROW_CLASS
              : cn(
                  "shadow-[0_0_0_1px_color-mix(in_srgb,var(--border)_50%,transparent)]",
                  ROW_BG,
                ),
          ),
        className,
      )}
    >
      <div className="flex min-w-0 items-center gap-3">
        <span
          className={cn(
            "inline-flex size-8 shrink-0 aspect-square items-center justify-center rounded-full text-sm font-semibold tabular-nums",
            medalBadge ?? RANK_BADGE_BG,
          )}
        >
          {formatRankLabel(index)}
        </span>
        <span className="inline-flex size-8 shrink-0 aspect-square min-[420px]:size-10">
          <UserAvatar
            photoUrl={resolveLeaderboardAvatarUrl(entry.photo_url, {
              isMe,
              meStoredAvatar,
              meInitDataPhoto,
            })}
            fallbackPhotoUrl={resolveLeaderboardAvatarFallback(entry.photo_url, {
              isMe,
              meStoredAvatar,
              meInitDataPhoto,
            })}
            name={entry.name}
            /* Desktop list panel uses elevated rows — default avatar must not match them. */
            className="size-full rounded-full lg:bg-surface"
            sizes="40px"
          />
        </span>
        <span className="min-w-0 truncate text-sm font-medium">{entry.name}</span>
      </div>
      {showPrize ? (
        <div className="flex w-full items-center justify-center">
          {prizeImageSrc ? (
            <span
              className={cn(
                "inline-flex size-[38.4px] shrink-0 aspect-square items-center justify-center overflow-hidden",
                CHIP_BG,
              )}
            >
              <img src={prizeImageSrc} alt="" className="h-full w-full object-cover" decoding="async" />
            </span>
          ) : hasPrize ? (
            <span
              className={cn(
                "inline-flex size-[38.4px] shrink-0 aspect-square items-center justify-center gap-px text-price",
                CHIP_BG,
              )}
              title={prizeLabelDisplay}
            >
              <span
                className={cn(
                  "font-semibold leading-none tabular-nums",
                  showStarsMark || showPremiumMark
                    ? "text-[11px]"
                    : "text-[9px] tracking-tight",
                )}
              >
                {prizeLabelDisplay}
              </span>
              {showStarsMark ? <StarsMark className="h-3 w-3 shrink-0" /> : null}
              {showPremiumMark ? (
                <CrownIcon className="h-3 w-3 shrink-0" color="currentColor" />
              ) : null}
            </span>
          ) : null}
        </div>
      ) : null}
      <span
        className={cn(
          "inline-flex h-[41.6px] w-16 shrink-0 flex-col items-center justify-center gap-0.5 rounded-full px-1 leading-none text-primary",
          "bg-[color-mix(in_srgb,var(--primary)_16%,transparent)]",
        )}
        title={amountFull || amountChipTitle}
      >
        <span className="max-w-full truncate text-[11px] font-semibold tabular-nums">
          {amountChip.value}
        </span>
        <span className="max-w-full truncate text-[9px] font-semibold uppercase tracking-wide text-primary/70">
          {amountChip.currencyLabel}
        </span>
      </span>
    </div>
  );
}

export function HomeLeaderboardCard({
  onReadyChange,
}: {
  onReadyChange?: (ready: boolean) => void;
}) {
  const {
    locale,
    user,
    publicConfig,
    photoUrl: meAvatarUrl,
    photoThumbUrl: meAvatarThumbUrl,
    initDataPhotoUrl: meInitDataPhotoUrl,
  } = useAuth();
  const { currencyId } = useAppCurrency();
  const browserDesktop = useBrowserDesktopShell();
  const t = dictionaries[locale];
  const [period, setPeriod] = useState<LeaderboardPeriod>("daily");
  const [visibleCount, setVisibleCount] = useState(REVEAL_PAGE);
  const [helpOpen, setHelpOpen] = useState(false);
  const sentinelRef = useRef<HTMLDivElement | null>(null);

  const fetcher = useCallback(() => apiFetch<LeaderboardsPayload>("/leaderboards"), []);
  const leaderboardStaleMs = 20_000;
  const { data, loading, refreshing, reload } = useCachedQuery<LeaderboardsPayload>(
    "home:leaderboards",
    fetcher,
    { staleMs: leaderboardStaleMs },
  );
  useDomainEventReload([...LEADERBOARD_DOMAIN_EVENTS], reload, {
    invalidatePrefix: "home:leaderboards",
    debounceMs: 150,
  });

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      if (isQueryCacheFresh("home:leaderboards", leaderboardStaleMs)) return;
      void reload({ silent: true }).catch(() => undefined);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [reload]);

  const onRefresh = useCallback(() => {
    if (refreshing) return;
    void reload({ silent: true }).catch(() => {
      /* keep current list */
    });
  }, [refreshing, reload]);

  const warmBoardAvatars = useCallback(
    (rows: LeaderboardEntry[]) => {
      warmImageUrls(
        rows.map((row) => row.photo_url),
        24,
      );
      if (meAvatarUrl) warmImageUrls([meAvatarUrl], 1);
    },
    [meAvatarUrl],
  );

  const onCycleExpired = useCallback(() => {
    void reload({ silent: true }).catch(() => {
      /* keep current list */
    });
  }, [reload]);

  const prizeMode = data?.mode === "prize" && data.prize != null;
  const entries = useMemo(() => {
    if (prizeMode && data?.prize) {
      return data.prize.entries.slice(0, LEADERBOARD_MAX);
    }
    return (data?.[period] ?? []).slice(0, LEADERBOARD_MAX);
  }, [data, period, prizeMode]);
  // Hide prize column until at least one active slot is configured (no empty "—" chips).
  const showPrizeColumn = useMemo(
    () =>
      prizeMode &&
      entries.some(
        (entry) => Boolean((entry.prize_label ?? "").trim() || entry.prize_image_url),
      ),
    [entries, prizeMode],
  );

  // Stamp when this payload object arrived so the countdown can age remaining_ms
  // across tab switches / effect remounts without rewinding to fetch-time.
  const payloadClockRef = useRef<{ data: LeaderboardsPayload | undefined; receivedAt: number }>({
    data: undefined,
    receivedAt: 0,
  });
  if (data !== payloadClockRef.current.data) {
    payloadClockRef.current = { data, receivedAt: Date.now() };
  }
  const payloadReceivedAt = payloadClockRef.current.receivedAt;

  const cycleRemainingMs = useMemo(() => {
    if (prizeMode && data?.prize) {
      // Prize only: week bounds + remaining_ms from Asia/Tashkent on backend.
      // Do not use periods[*], user.timezone, or device TZ for this countdown.
      const prizeClock: LeaderboardCycleBounds = {
        ...data.prize,
        timezone: data.prize.timezone || PRIZE_LEADERBOARD_TIMEZONE,
      };
      return cycleRemainingFromBounds(prizeClock, data.server_now);
    }
    // Periodic: viewer-local day/week/month from periods[period] (not Tashkent).
    return cycleRemainingFromBounds(data?.periods?.[period], data?.server_now);
  }, [data, period, prizeMode]);

  const countdown = useAuthoritativeCountdown(
    cycleRemainingMs,
    payloadReceivedAt,
    t.leaderboardCountdown,
    onCycleExpired,
  );
  const busy = loading && !data;

  useEffect(() => {
    onReadyChange?.(!busy);
  }, [busy, onReadyChange]);

  useEffect(() => {
    setVisibleCount(REVEAL_PAGE);
  }, [period, data, prizeMode]);

  const visible = entries.slice(0, visibleCount);
  const hasMore = visibleCount < entries.length;

  useEffect(() => {
    if (!entries.length) return;
    warmBoardAvatars(entries);
  }, [entries, warmBoardAvatars]);

  const myStanding = useMemo(() => {
    if (!user) return null;
    const index = entries.findIndex((entry) => Number(entry.user_id) === Number(user.id));
    if (index < 0) return null;
    return { entry: entries[index], index };
  }, [entries, user]);

  const showMeFloat = myStanding != null && !busy;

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
    <section
      className={cn(
        "flex min-h-0 flex-1 flex-col gap-4",
        /* Desktop: clear space under the list so the fixed “me” card does not cover rows. */
        showMeFloat &&
          browserDesktop &&
          "pb-[calc(4.75rem+var(--space-page-y))]",
      )}
    >
      {prizeMode ? (
        <div className="shrink-0 rounded-[16px] bg-surface p-4 shadow-none">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <span
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-primary-foreground"
                style={{ backgroundColor: "var(--primary)" }}
                aria-hidden
              >
                <Trophy size={20} weight="fill" />
              </span>
              <p className="truncate text-base font-semibold tracking-tight text-foreground">
                {t.navRating}
              </p>
            </div>
            <button
              type="button"
              className={cn(
                "flex h-[50px] w-[50px] shrink-0 items-center justify-center rounded-full px-0",
                "bg-surface-elevated text-muted-foreground transition hover:bg-surface-hover hover:text-foreground",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
              aria-label={t.leaderboardHelpAria}
              onClick={() => setHelpOpen(true)}
            >
              <Question size={22} weight="bold" className="shrink-0" aria-hidden />
            </button>
          </div>

          <div className="mt-4 flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-3">
              <p className="text-[11px] font-medium text-primary">{t.leaderboardEndsIn}</p>
              <p className="text-[11px] font-medium text-muted-foreground">{t.leaderboardParticipants}</p>
            </div>
            <div className="flex justify-between gap-3">
              <div
                className="inline-flex max-w-[min(100%,14rem)] min-w-0 items-center gap-1.5 rounded-full px-3 py-1.5"
                style={{
                  backgroundColor: "color-mix(in srgb, var(--primary) 14%, transparent)",
                }}
              >
                <Clock size={14} weight="bold" className="shrink-0 text-primary" aria-hidden />
                <span className="truncate text-sm font-semibold tabular-nums text-primary">
                  {busy ? "—" : countdown}
                </span>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <UsersThree size={18} weight="fill" className="shrink-0 text-primary" aria-hidden />
                <span className="text-sm font-semibold tabular-nums text-foreground">
                  {busy ? "—" : formatInteger(entries.length)}
                </span>
              </div>
            </div>
          </div>

          <p className="mt-4 text-center text-xs leading-relaxed text-muted-foreground">
            {t.leaderboardHeroBody}
          </p>
        </div>
      ) : (
        <>
          <div className="flex min-w-0 shrink-0 items-center gap-3 rounded-[16px] bg-surface p-4">
            <span
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
              aria-hidden
            >
              <ChartLine size={22} weight="bold" />
            </span>
            <div className="min-w-0 flex-1">
              <LeaderboardFitTitle text={t.leaderboardTitle} size="base" layout="column" />
              <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                {t.leaderboardSubtitle}
              </p>
            </div>
          </div>
          <div
            className="flex shrink-0 gap-1 rounded-full bg-surface p-1"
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
        </>
      )}

      <div
        className={cn(
          "relative flex min-h-0 flex-1 flex-col gap-1.5 lg:rounded-[16px] lg:bg-surface lg:p-3",
          /* Mobile: float sits above bottom nav — pad inside the list. */
          showMeFloat && !browserDesktop && "pb-[4.75rem]",
        )}
      >
        {prizeMode && !busy ? (
          <div
            className={cn(ROW_GRID_PRIZE, "border-b border-border-subtle py-3 pl-3 pr-4")}
            role="row"
          >
            <div className="flex w-fit max-w-full min-w-0 items-center gap-2">
              <Trophy
                size={20}
                weight="fill"
                className="ml-1 shrink-0 text-primary"
                aria-hidden
              />
              <LeaderboardFitTitle text={t.leaderboardColBuyers} size="sm" />
              <button
                type="button"
                className={cn(
                  "inline-flex size-6 shrink-0 items-center justify-center rounded-full p-0 text-primary",
                  "transition hover:bg-surface-hover",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  "disabled:pointer-events-none disabled:opacity-40",
                )}
                aria-label={t.refresh}
                aria-busy={refreshing}
                disabled={refreshing}
                onClick={() => void onRefresh()}
              >
                {refreshing ? (
                  <span className="inline-flex -scale-x-100" aria-hidden>
                    <Spinner size={16} className="text-primary" label={t.refresh} />
                  </span>
                ) : (
                  <ArrowClockwise size={16} weight="bold" className="-scale-x-100" aria-hidden />
                )}
              </button>
            </div>
            <span className="truncate text-center text-xs font-semibold text-muted-foreground">
              {t.leaderboardColPrize}
            </span>
            <span className="truncate text-center text-xs font-semibold text-muted-foreground">
              {t.leaderboardColAmount}
            </span>
          </div>
        ) : null}

        {busy ? (
          <>
            <Skeleton className="h-12 w-full rounded-full" />
            <Skeleton className="h-12 w-full rounded-full" />
            <Skeleton className="h-12 w-full rounded-full" />
          </>
        ) : entries.length === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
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
                <PrizeLeaderboardRow
                  key={`${entry.user_id}-${index}`}
                  entry={entry}
                  index={index}
                  isMe={isMe}
                  locale={locale}
                  currencyId={currencyId}
                  publicConfig={publicConfig}
                  showPrize={showPrizeColumn}
                  meStoredAvatar={meAvatarThumbUrl || meAvatarUrl}
                  meInitDataPhoto={meInitDataPhotoUrl}
                />
              );
            })}
            <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
          </>
        )}
      </div>

      {showMeFloat && myStanding ? (
        <div
          className={cn(
            "starpay-fixed-frame pointer-events-none fixed z-[35]",
            browserDesktop
              ? "px-[var(--space-page-x)]"
              : "left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
          )}
          style={{
            bottom: browserDesktop
              ? "var(--space-page-y)"
              : "calc(var(--mobile-bottom-nav-offset) + var(--mobile-bottom-nav-height) + 0.5rem + env(safe-area-inset-bottom, 0px) + var(--tg-safe-bottom, 0px) + var(--tg-content-safe-bottom, 0px))",
          }}
        >
          <div
            className={cn(
              "pointer-events-auto rounded-full shadow-[var(--nav-float-shadow)]",
              browserDesktop && "mx-auto w-full max-w-[600px]",
            )}
          >
            <PrizeLeaderboardRow
              entry={myStanding.entry}
              index={myStanding.index}
              isMe
              locale={locale}
              currencyId={currencyId}
              publicConfig={publicConfig}
              showPrize={showPrizeColumn}
              meStoredAvatar={meAvatarThumbUrl || meAvatarUrl}
              meInitDataPhoto={meInitDataPhotoUrl}
            />
          </div>
        </div>
      ) : null}

      <LeaderboardHelpSheet open={helpOpen} onClose={() => setHelpOpen(false)} />
    </section>
  );
}
