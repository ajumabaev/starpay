"use client";

import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { UserAvatar } from "@/components/ui/user-avatar";
import { cn } from "@/lib/cn";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

/**
 * Prize / rank chips — mobile elevated on surface rows; desktop list panel uses recessed surface.
 * Kept in sync with rating (`HomeLeaderboardCard`) rows.
 */
export const LEADERBOARD_CHIP_BG =
  "rounded-full bg-surface-elevated text-foreground lg:bg-surface";

const RANK_BADGE_BG = "bg-surface-elevated text-foreground lg:bg-surface";

const ROW_BG = "bg-surface text-foreground lg:bg-surface-elevated";

/** Rows inside a `bg-surface` panel (giveaway detail — same as rating `lg:` nest). */
const ROW_BG_IN_SURFACE = "bg-surface-elevated text-foreground";
const RANK_BADGE_IN_SURFACE = "bg-surface text-foreground";

const ME_ROW_CLASS = cn(
  "bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface))] text-foreground",
  "lg:bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface-elevated))]",
  "shadow-[0_0_0_1px_color-mix(in_srgb,var(--primary)_24%,transparent)]",
);

const ME_ROW_IN_SURFACE_CLASS = cn(
  "bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface-elevated))] text-foreground",
  "shadow-[0_0_0_1px_color-mix(in_srgb,var(--primary)_24%,transparent)]",
);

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

export const LEADERBOARD_ROW_GRID_PRIZE =
  "grid grid-cols-[minmax(0,1fr)_64px_64px] items-center gap-3";
export const LEADERBOARD_ROW_GRID_PLAIN =
  "grid grid-cols-[minmax(0,1fr)_64px] items-center gap-3";

const ROW_GRID_PLAIN_COMPACT =
  "grid grid-cols-[minmax(0,1fr)_56px] items-center gap-2";

function formatRankLabel(index: number): string {
  const rank = index + 1;
  return rank > 999 ? "999+" : String(rank);
}

export type LeaderboardMetricRowProps = {
  /** Zero-based place in the list. */
  index: number;
  name: string;
  photoUrl?: string | null;
  fallbackPhotoUrl?: string | null;
  isMe?: boolean;
  chipValue?: string;
  /** Replaces the trailing metric chip (e.g. giveaway won-prize image). */
  chipSlot?: ReactNode;
  /** Shown under the value in the metric chip (rating currency label). */
  chipLabel?: string;
  /** Replaces ``chipLabel`` when set (e.g. ticket icon in giveaways). */
  chipIcon?: ReactNode;
  chipTitle?: string;
  /** Contest prize column between name and amount chip. */
  middle?: ReactNode;
  /** Giveaway top participants — 44px; winners — 73.6px. */
  density?: "default" | "compact" | "relaxed";
  /** Omit place badge (giveaway winners). */
  hideRank?: boolean;
  className?: string;
};

export function LeaderboardMetricRow({
  index,
  name,
  photoUrl,
  fallbackPhotoUrl,
  isMe = false,
  chipValue = "",
  chipSlot,
  chipLabel,
  chipIcon,
  chipTitle,
  middle,
  density = "default",
  hideRank = false,
  className,
}: LeaderboardMetricRowProps) {
  const { initDataPhotoUrl } = useAuth();
  const viewerPhotoUrl =
    isMe && isTelegramMiniApp() && initDataPhotoUrl ? initDataPhotoUrl : photoUrl;
  const viewerInitDataPrimary = isMe && isTelegramMiniApp() && Boolean(initDataPhotoUrl);
  const viewerFallback = viewerInitDataPrimary ? null : fallbackPhotoUrl;
  const compact = density === "compact";
  const relaxed = density === "relaxed";
  /** Giveaway detail lists sit on `bg-surface` — use elevated rows on mobile too. */
  const nestedOnSurface = compact || relaxed;
  const rowFill = nestedOnSurface ? ROW_BG_IN_SURFACE : ROW_BG;
  const rankFill = nestedOnSurface ? RANK_BADGE_IN_SURFACE : RANK_BADGE_BG;
  const meRowFill = nestedOnSurface ? ME_ROW_IN_SURFACE_CLASS : ME_ROW_CLASS;
  const medalRow = hideRank || relaxed ? undefined : index < 3 ? MEDAL_ROW_CLASS[index] : undefined;
  const medalBadge = hideRank || relaxed ? undefined : index < 3 ? MEDAL_BADGE_CLASS[index] : undefined;
  const chipTitleResolved =
    chipTitle ?? (chipLabel ? `${chipValue} ${chipLabel}` : chipValue);

  return (
    <div
      role="row"
      className={cn(
        middle
          ? LEADERBOARD_ROW_GRID_PRIZE
          : compact
            ? ROW_GRID_PLAIN_COMPACT
            : LEADERBOARD_ROW_GRID_PLAIN,
        relaxed ? "rounded-[12px] text-foreground" : "rounded-full text-foreground",
        relaxed
          ? "h-[73.6px] min-h-[73.6px] px-3 py-0"
          : compact
            ? "h-11 min-h-11 px-2.5 py-0"
            : "px-3 py-2",
        medalRow ??
          cn(
            isMe
              ? meRowFill
              : cn("shadow-[0_0_0_1px_color-mix(in_srgb,var(--border)_50%,transparent)]", rowFill),
          ),
        className,
      )}
    >
      <div
        className={cn(
          "flex min-w-0 items-center",
          compact ? "gap-2" : relaxed ? "gap-3" : "gap-3",
        )}
      >
        {hideRank ? null : (
          <span
            className={cn(
              "inline-flex shrink-0 aspect-square items-center justify-center rounded-full font-semibold tabular-nums",
              compact ? "size-7 text-xs" : "size-8 text-sm",
              medalBadge ?? rankFill,
            )}
          >
            {formatRankLabel(index)}
          </span>
        )}
        <span
          className={cn(
            "inline-flex shrink-0 aspect-square",
            compact ? "size-7" : relaxed ? "size-10" : "size-8 min-[420px]:size-10",
          )}
        >
          <UserAvatar
            photoUrl={viewerPhotoUrl}
            fallbackPhotoUrl={viewerFallback}
            initDataPrimary={viewerInitDataPrimary}
            name={name}
            className={cn(
              "size-full rounded-full",
              nestedOnSurface ? "bg-surface" : "lg:bg-surface",
            )}
            sizes={compact ? "28px" : relaxed ? "40px" : "40px"}
          />
        </span>
        <span
          className={cn(
            "min-w-0 truncate font-medium",
            compact ? "text-[13px] leading-tight" : relaxed ? "text-[15px] leading-tight" : "text-sm",
          )}
        >
          {name}
        </span>
      </div>
      {middle ? <div className="flex w-full items-center justify-center">{middle}</div> : null}
      {chipSlot ? (
        <div className="flex shrink-0 items-center justify-end" title={chipTitleResolved}>
          {chipSlot}
        </div>
      ) : (
      <span
        className={cn(
          "inline-flex shrink-0 items-center justify-center rounded-full leading-none text-primary",
          "bg-[color-mix(in_srgb,var(--primary)_16%,transparent)]",
          compact ? "h-8 w-14 px-1" : "h-[41.6px] w-16 px-1.5",
          chipIcon ? "flex-row gap-0.5" : "flex-col gap-0.5",
        )}
        title={chipTitleResolved}
      >
        {chipIcon ? (
          <>
            {chipIcon}
            <span
              className={cn(
                "max-w-full truncate font-semibold tabular-nums",
                compact ? "text-[10px]" : relaxed ? "text-[10px]" : "text-[11px]",
              )}
            >
              {chipValue}
            </span>
          </>
        ) : (
          <>
            <span
              className={cn(
                "max-w-full truncate font-semibold tabular-nums",
                compact ? "text-[10px]" : relaxed ? "text-[10px] leading-tight" : "text-[11px]",
              )}
            >
              {chipValue}
            </span>
            {chipLabel ? (
              <span
                className={cn(
                  "max-w-full truncate font-semibold uppercase tracking-wide text-primary/70",
                  compact ? "text-[8px]" : "text-[9px]",
                )}
              >
                {chipLabel}
              </span>
            ) : null}
          </>
        )}
      </span>
      )}
    </div>
  );
}