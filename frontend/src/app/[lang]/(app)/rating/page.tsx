"use client";

import { ShoppingBag, UsersThree } from "@phosphor-icons/react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  HomeLeaderboardCard,
  type RatingBoardKind,
} from "@/components/home/home-leaderboard-card";
import { PageContainer } from "@/components/layout/page-section";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";

const RATING_TABS: {
  id: RatingBoardKind;
  labelKey: "ratingTabBuyers" | "ratingTabReferrals";
  Icon: typeof ShoppingBag;
}[] = [
  { id: "buyers", labelKey: "ratingTabBuyers", Icon: ShoppingBag },
  { id: "referrals", labelKey: "ratingTabReferrals", Icon: UsersThree },
];

export default function RatingPage() {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const [tab, setTab] = useState<RatingBoardKind>("buyers");
  const referralRatingEnabled = Boolean(publicConfig?.referral_prize_leaderboard_enabled);
  const boardKind: RatingBoardKind =
    tab === "referrals" && referralRatingEnabled ? "referrals" : "buyers";

  useEffect(() => {
    if (!referralRatingEnabled && tab === "referrals") {
      setTab("buyers");
    }
  }, [referralRatingEnabled, tab]);

  return (
    <PageContainer maxWidth="buy-form" className="flex min-h-0 flex-1 flex-col gap-3 lg:gap-4">
      {referralRatingEnabled ? (
        <div
          className="flex shrink-0 gap-1 rounded-full bg-surface p-1"
          role="tablist"
          aria-label={t.ratingTitle}
        >
          {RATING_TABS.map(({ id, labelKey, Icon }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setTab(id)}
                className={cn(
                  "flex h-[50px] flex-1 items-center justify-center gap-2 rounded-full px-2 py-2",
                  "text-center text-xs font-semibold transition sm:text-sm",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Icon size={18} weight={active ? "fill" : "regular"} className="shrink-0" aria-hidden />
                <span className="truncate">{t[labelKey]}</span>
              </button>
            );
          })}
        </div>
      ) : null}
      <HomeLeaderboardCard key={boardKind} kind={boardKind} />
    </PageContainer>
  );
}