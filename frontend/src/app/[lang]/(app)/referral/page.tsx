"use client";

import { useCallback, useMemo } from "react";
import { Coins, Gift, UserPlus, UsersThree } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { PageContainer } from "@/components/layout/page-section";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { formatCrypto } from "@/lib/format";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useReferralInviteesInfinite, useReferralSummary } from "@/lib/hooks/use-referral";
import { dictionaries } from "@/lib/i18n";
import { formatDecimal, formatInteger } from "@/lib/numbers";
import { shareReferralLink } from "@/lib/referral-share";
import { showToast } from "@/lib/toast-store";

function formatPercent(
  raw: string | number | null | undefined,
  fallback = "5",
): string {
  const n = Number(raw ?? fallback);
  if (!Number.isFinite(n) || n < 0) return fallback;
  if (n === 0) return "0";
  return formatDecimal(n, 2);
}

export default function ReferralPage() {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const { data: summary, loading: summaryLoading } = useReferralSummary();
  const {
    items: invitees,
    loading: inviteesLoading,
    loadingMore,
    hasMore,
    sentinelRef,
  } = useReferralInviteesInfinite();

  const inviteLink = summary?.deep_link || "";
  const summaryBusy = summaryLoading && !summary;
  const inviteesBusy = inviteesLoading && invitees.length === 0;
  const actionsDisabled = summaryBusy || !inviteLink;
  const inviteeBonus = summary?.invitee_bonus;
  const showInviteeBonus = Boolean(inviteeBonus?.is_invitee);

  const inviteHint = useMemo(() => {
    const pct = formatPercent(summary?.referrer_percent);
    return t.referralInviteHint.replace("{percentage}", pct);
  }, [summary?.referrer_percent, t.referralInviteHint]);

  const inviteeBonusHint = useMemo(() => {
    if (!inviteeBonus) return "";
    const completed = Math.min(
      inviteeBonus.stages_total,
      Math.max(0, inviteeBonus.stages_completed),
    );
    if (completed >= inviteeBonus.stages_total) {
      return t.referralInviteeBonusDone;
    }
    const nextPct = formatPercent(inviteeBonus.percents[completed] ?? "0", "0");
    return t.referralInviteeBonusNext.replace("{percentage}", nextPct);
  }, [inviteeBonus, t.referralInviteeBonusDone, t.referralInviteeBonusNext]);

  // Copy only the deep link — share keeps the full marketing text.
  const onCopy = useCallback(() => {
    if (!inviteLink) return;
    copyWithFeedback(inviteLink, t.copied, t.actionFailed);
  }, [inviteLink, t]);

  const onShare = useCallback(async () => {
    if (!inviteLink) return;
    const result = await shareReferralLink(locale, inviteLink);
    if (result === "clipboard") {
      showToast(t.copied, "success", 1800, "referral:share-copy");
    } else if (result === "failed") {
      showToast(t.actionFailed, "error");
    }
  }, [inviteLink, locale, t]);

  const copyAction = useMemo(
    () => ({
      ariaLabel: t.referralCopy,
      disabled: actionsDisabled,
      onClick: onCopy,
      icon: "copy" as const,
    }),
    [actionsDisabled, onCopy, t.referralCopy],
  );

  useBottomCta({
    label: t.referralShare,
    disabled: actionsDisabled,
    onClick: onShare,
    secondary: copyAction,
  });

  return (
    <PageContainer className="flex flex-col gap-3">
      <div className="rounded-[14px] bg-surface p-4">
        <div className="flex items-center gap-3">
          <span
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
            aria-hidden
          >
            <UsersThree size={22} weight="fill" />
          </span>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-foreground">
              {t.referralInviteTitle}
            </p>
            <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
              {inviteHint}
            </p>
          </div>
        </div>
        <div className="mt-3 rounded-[10px] bg-surface-elevated px-3 py-2.5">
          {summaryBusy ? (
            <Skeleton className="h-4 w-full" />
          ) : (
            <p className="truncate font-mono text-xs text-foreground">
              {inviteLink || summary?.code || "—"}
            </p>
          )}
        </div>
      </div>

      {showInviteeBonus && inviteeBonus ? (
        <div className="rounded-[14px] bg-surface p-4">
          <div className="flex items-center gap-3">
            <span
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
              aria-hidden
            >
              <Gift size={22} weight="fill" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-foreground">
                {t.referralInviteeBonusTitle}
              </p>
              <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                {t.referralInviteeBonusHint}
              </p>
            </div>
          </div>

          <div className="mt-3 grid grid-cols-3 gap-1.5">
            {Array.from({ length: inviteeBonus.stages_total }, (_, i) => {
              const done = i < inviteeBonus.stages_completed;
              const current = i === inviteeBonus.stages_completed;
              const pct = formatPercent(inviteeBonus.percents[i] ?? "0", "0");
              return (
                <div
                  key={i}
                  className={cn(
                    "rounded-[10px] px-2 py-2 text-center",
                    done
                      ? "bg-surface-elevated/60 text-muted-foreground"
                      : current
                        ? "bg-primary/15 text-primary"
                        : "bg-surface-elevated text-foreground",
                  )}
                >
                  <p className="text-[10px] font-medium uppercase tracking-wide opacity-80">
                    {t.referralInviteeStage.replace("{n}", String(i + 1))}
                  </p>
                  <p className="mt-0.5 text-sm font-semibold tabular-nums">{pct}%</p>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-2">
        <div className="rounded-[16px] bg-surface p-4">
          <div className="flex items-center gap-2 text-muted-foreground">
            <UserPlus size={16} weight="bold" />
            <span className="text-xs">{t.referralInvitees}</span>
          </div>
          {summaryBusy ? (
            <Skeleton className="mt-2 h-7 w-12" />
          ) : (
            <p className="mt-2 text-xl font-semibold tabular-nums text-foreground">
              {formatInteger(summary?.invitee_count ?? 0)}
            </p>
          )}
        </div>
        <div className="rounded-[16px] bg-surface p-4">
          <div className="flex items-center gap-2 text-muted-foreground">
            <Coins size={16} weight="bold" />
            <span className="text-xs">{t.referralEarned}</span>
          </div>
          {summaryBusy ? (
            <Skeleton className="mt-2 h-7 w-24" />
          ) : (
            <p className="mt-2 inline-flex items-center gap-1.5 text-xl font-semibold tabular-nums text-foreground">
              <span>{formatCrypto(summary?.lifetime_referrer_earned_stars ?? "0")}</span>
              <StarsMark className="h-5 w-5 shrink-0" />
            </p>
          )}
        </div>
      </div>

      <section>
        <div className="mb-2 flex items-center px-1">
          <h2 className="text-xs font-semibold tracking-wide text-foreground">
            {t.referralListTitle}
          </h2>
        </div>
        {inviteesBusy ? (
          <div className="flex flex-col gap-1.5">
            <Skeleton className="h-[72px] w-full rounded-[16px]" />
            <Skeleton className="h-[72px] w-full rounded-[16px]" />
            <Skeleton className="h-[72px] w-full rounded-[16px]" />
          </div>
        ) : invitees.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 rounded-[16px] bg-surface px-4 py-16">
            <span
              className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary bg-surface-elevated"
              aria-hidden
            >
              <UsersThree size={34} weight="fill" />
            </span>
            <p className="text-center text-sm text-muted-foreground">{t.referralEmpty}</p>
          </div>
        ) : (
          <div className="relative">
            <ul className="flex flex-col gap-1.5">
              {invitees.map((row, index) => (
                <li
                  key={`${row.display_name}-${row.completed_orders}-${row.earned_stars}-${index}`}
                  className="flex h-[72px] items-center justify-between gap-3 overflow-hidden rounded-[16px] bg-surface px-4"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-foreground">
                      {[row.first_name, row.last_name].filter(Boolean).join(" ") ||
                        row.display_name}
                    </p>
                    {row.completed_orders > 0 ? (
                      <p className="text-xs text-muted-foreground">
                        {t.referralOrdersCount.replace(
                          "{count}",
                          formatInteger(row.completed_orders),
                        )}
                      </p>
                    ) : null}
                  </div>
                  <p className="inline-flex shrink-0 items-center gap-1 text-sm font-medium tabular-nums text-price">
                    <span>{formatCrypto(row.earned_stars)}</span>
                    <StarsMark className="h-3.5 w-3.5 shrink-0" />
                  </p>
                </li>
              ))}
            </ul>
            <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
            {loadingMore ? (
              <Skeleton className="mt-1.5 h-[72px] w-full rounded-[16px]" />
            ) : null}
          </div>
        )}
      </section>
    </PageContainer>
  );
}
