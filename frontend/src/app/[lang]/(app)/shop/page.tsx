"use client";

import { CaretRight, CopySimple, UsersThree } from "@phosphor-icons/react";
import { useCallback, useMemo, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { CrownIcon } from "@/components/icons/crown-icon";
import { StarIcon } from "@/components/icons/star-icon";
import { HomeAnnouncementBanner } from "@/components/home/home-announcement-banner";
import { HomeDiscountCard } from "@/components/home/home-discount-card";
import { HomeSpendGiftsCarousel } from "@/components/home/home-spend-gifts-carousel";
import { PageContainer } from "@/components/layout/page-section";
import { Button } from "@/components/ui/button";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { useReferralSummary } from "@/lib/hooks/use-referral";
import { useShopAnnouncements } from "@/lib/hooks/use-shop-announcements";
import { useSpendGifts } from "@/lib/hooks/use-spend-gifts";
import { dictionaries } from "@/lib/i18n";
import { formatDecimal } from "@/lib/numbers";
import { shareReferralLink } from "@/lib/referral-share";
import { showToast } from "@/lib/toast-store";

function formatPercent(raw: string | number | null | undefined, fallback = "5"): string {
  const n = Number(raw ?? fallback);
  if (!Number.isFinite(n) || n < 0) return fallback;
  if (n === 0) return "0";
  return formatDecimal(n, 2);
}

export default function ShopHomePage() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const { data: summary, loading: summaryLoading } = useReferralSummary(Boolean(user));
  const { loading: announcementsLoading, data: announcementsData } = useShopAnnouncements();
  const { loading: spendLoading, visible: spendVisible, data: spendData } = useSpendGifts();
  const [sharing, setSharing] = useState(false);

  const inviteLink = summary?.deep_link || "";
  const summaryBusy = Boolean(user) && summaryLoading && !summary;
  const announcementsBusy = announcementsLoading && !announcementsData;
  const spendBusy = Boolean(user) && spendVisible && spendLoading && !spendData;
  const shopContentReady = !summaryBusy && !announcementsBusy && !spendBusy;
  usePageOnboardingReady("/shop", shopContentReady);
  const actionsDisabled = summaryBusy || !inviteLink || sharing;

  const inviteHint = useMemo(() => {
    const pct = formatPercent(summary?.referrer_percent);
    return t.referralInviteHint.replace("{percentage}", pct);
  }, [summary?.referrer_percent, t.referralInviteHint]);

  const onCopy = useCallback(() => {
    if (!inviteLink) return;
    void copyWithFeedback(inviteLink, t.copied, t.actionFailed);
  }, [inviteLink, t.actionFailed, t.copied]);

  const onShare = useCallback(async () => {
    if (!inviteLink || sharing) return;
    setSharing(true);
    try {
      const result = await shareReferralLink(locale, inviteLink);
      if (result === "failed") showToast(t.actionFailed, "error");
      else if (result === "clipboard") showToast(t.copied, "success");
    } finally {
      setSharing(false);
    }
  }, [inviteLink, locale, sharing, t.actionFailed, t.copied]);

  return (
    <PageContainer className="flex flex-col gap-3 lg:gap-4">
      <div
        className="flex items-center justify-between gap-2"
        data-onboard="home-products"
      >
        {(
          [
            { href: "/stars", label: t.productStars, Icon: StarIcon },
            { href: "/premium", label: t.productPremium, Icon: CrownIcon },
          ] as const
        ).map(({ href, label, Icon }) => (
          <LocalizedLink
            key={href}
            href={href}
            prefetch
            className={cn(
              "flex flex-1 h-[72px] items-center gap-3 rounded-full bg-surface px-4",
              "transition hover:bg-surface-hover",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
              <Icon className="h-5 w-5" color="currentColor" />
            </span>
            <span className="min-w-0 flex-1 truncate text-left text-sm font-semibold text-foreground">
              {label}
            </span>
            <CaretRight
              size={16}
              weight="bold"
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
          </LocalizedLink>
        ))}
      </div>

      <HomeAnnouncementBanner />

      <HomeDiscountCard />

      {user ? (
        <div className="flex flex-col gap-3 lg:flex-row lg:items-stretch lg:gap-4">
          <section
            className="flex flex-col rounded-[14px] bg-surface p-4 lg:min-h-0 lg:min-w-0 lg:flex-1 lg:p-5"
            data-onboard="home-referral"
          >
            <LocalizedLink
              href="/referral"
              prefetch
              className={cn(
                "flex items-center gap-3 rounded-[10px]",
                "transition hover:opacity-90",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
            >
              <span
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
                aria-hidden
              >
                <UsersThree size={22} weight="fill" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-foreground">{t.referralInviteTitle}</p>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground lg:mt-1.5">
                  {inviteHint}
                </p>
              </div>
            </LocalizedLink>
            <div className="mt-4 hidden flex-col gap-3 lg:mt-3 lg:flex lg:flex-1 lg:justify-end">
              <div className="relative">
                <input
                  readOnly
                  tabIndex={-1}
                  value={inviteLink}
                  aria-label={t.referralCopy}
                  className={cn(
                    "starpay-field h-12 w-full cursor-default rounded-full border border-border",
                    "bg-surface pl-4 pr-11 text-[12.5px] font-medium text-foreground",
                    "outline-none focus:border-border focus:outline-none focus:ring-0",
                  )}
                />
                <button
                  type="button"
                  className={cn(
                    "absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center",
                    "text-muted-foreground transition-colors hover:text-foreground",
                    "disabled:pointer-events-none disabled:opacity-40",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface",
                  )}
                  disabled={actionsDisabled}
                  aria-label={t.referralCopy}
                  onClick={onCopy}
                >
                  <CopySimple size={20} weight="bold" aria-hidden />
                </button>
              </div>
            </div>

            <div className="mt-4 flex gap-2 lg:hidden">
              <Button
                type="button"
                className="min-w-0 flex-1"
                disabled={actionsDisabled}
                loading={sharing}
                onClick={() => void onShare()}
              >
                {t.referralShare}
              </Button>
              <Button
                type="button"
                variant="ghost"
                className="h-[50px] w-[50px] shrink-0 px-0"
                disabled={actionsDisabled}
                aria-label={t.referralCopy}
                onClick={onCopy}
              >
                <CopySimple size={22} weight="bold" className="shrink-0" aria-hidden />
              </Button>
            </div>
          </section>
          <HomeSpendGiftsCarousel className="lg:min-w-0" />
        </div>
      ) : null}
    </PageContainer>
  );
}
