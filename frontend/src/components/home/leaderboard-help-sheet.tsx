"use client";

import { ChartLine, Gift, Lightning, ShareNetwork, UsersThree } from "@phosphor-icons/react";
import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import type { RatingBoardKind } from "@/components/home/home-leaderboard-card";
import { CrownIcon } from "@/components/icons/crown-icon";
import { StarIcon } from "@/components/icons/star-icon";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";

function fillHelp(
  template: string,
  vars: { stars: string; premium: string; telegram: string },
): string {
  return template
    .replaceAll("{stars}", vars.stars)
    .replaceAll("{premium}", vars.premium)
    .replaceAll("{telegram}", vars.telegram);
}

function HelpStepRow({
  icon,
  iconClass,
  title,
  body,
}: {
  icon: ReactNode;
  iconClass: string;
  title: string;
  body: string;
}) {
  return (
    <div className="flex items-start gap-3">
      <span
        className={cn(
          "inline-flex size-11 shrink-0 items-center justify-center rounded-full",
          iconClass,
        )}
        aria-hidden
      >
        {icon}
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <p className="text-sm font-semibold text-foreground">{title}</p>
        <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{body}</p>
      </div>
    </div>
  );
}

type Props = {
  open: boolean;
  onClose: () => void;
  kind?: RatingBoardKind;
};

export function LeaderboardHelpSheet({ open, onClose, kind = "buyers" }: Props) {
  const { locale } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];
  const referral = kind === "referrals";
  const productVars = {
    stars: t.productStars,
    premium: t.productPremium,
    telegram: t.brandTelegram,
  };

  const buyerSteps = [
    {
      key: "stars",
      icon: <StarIcon className="h-5 w-5" color="currentColor" />,
      iconClass: "bg-[color-mix(in_srgb,var(--primary)_22%,transparent)] text-primary",
      title: fillHelp(t.leaderboardHelpStarsTitle, productVars),
      body: fillHelp(t.leaderboardHelpStarsBody, productVars),
    },
    {
      key: "premium",
      icon: <CrownIcon className="h-5 w-5" color="currentColor" />,
      iconClass: "bg-[color-mix(in_srgb,#E09A4A_22%,transparent)] text-[#F0C28A]",
      title: fillHelp(t.leaderboardHelpPremiumTitle, productVars),
      body: fillHelp(t.leaderboardHelpPremiumBody, productVars),
    },
    {
      key: "gifts",
      icon: <Gift className="h-5 w-5" weight="fill" />,
      iconClass: "bg-[color-mix(in_srgb,#3B82F6_20%,transparent)] text-[#7EB6FF]",
      title: t.leaderboardHelpGiftsTitle,
      body: t.leaderboardHelpGiftsBody,
    },
    {
      key: "active",
      icon: <ChartLine className="h-5 w-5" weight="bold" />,
      iconClass: "bg-[color-mix(in_srgb,#22C55E_20%,transparent)] text-[#86EFAC]",
      title: t.leaderboardHelpActiveTitle,
      body: t.leaderboardHelpActiveBody,
    },
  ];

  const referralSteps = [
    {
      key: "invite",
      icon: <ShareNetwork className="h-5 w-5" weight="bold" />,
      iconClass: "bg-[color-mix(in_srgb,var(--primary)_22%,transparent)] text-primary",
      title: t.leaderboardReferralHelpInviteTitle,
      body: t.leaderboardReferralHelpInviteBody,
    },
    {
      key: "earn",
      icon: <UsersThree className="h-5 w-5" weight="fill" />,
      iconClass: "bg-[color-mix(in_srgb,#E09A4A_22%,transparent)] text-[#F0C28A]",
      title: t.leaderboardReferralHelpEarnTitle,
      body: t.leaderboardReferralHelpEarnBody,
    },
    {
      key: "active",
      icon: <ChartLine className="h-5 w-5" weight="bold" />,
      iconClass: "bg-[color-mix(in_srgb,#22C55E_20%,transparent)] text-[#86EFAC]",
      title: t.leaderboardReferralHelpActiveTitle,
      body: t.leaderboardReferralHelpActiveBody,
    },
  ];

  const steps = referral ? referralSteps : buyerSteps;

  return (
    <ActionSheet
      open={open}
      onClose={onClose}
      title={referral ? t.leaderboardReferralHelpTitle : t.leaderboardHelpTitle}
      titleAlign="left"
      maxHeight="78%"
      fill
      bodyScroll={false}
    >
      <div className="flex h-full min-h-0 flex-col gap-4 pb-2 pt-1">
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain [-webkit-overflow-scrolling:touch]">
          <div className="flex flex-col gap-4 pr-0.5">
            {steps.map((step) => (
              <HelpStepRow
                key={step.key}
                icon={step.icon}
                iconClass={step.iconClass}
                title={step.title}
                body={step.body}
              />
            ))}
          </div>
        </div>

        <div className="flex shrink-0 flex-col gap-3">
          <div
            className={cn(
              "rounded-[14px] px-3.5 py-3",
              "bg-[color-mix(in_srgb,var(--primary)_12%,transparent)]",
            )}
          >
            <div className="flex items-center gap-2 text-primary">
              <Lightning size={16} weight="fill" className="shrink-0" aria-hidden />
              <p className="text-sm font-semibold">
                {referral ? t.leaderboardReferralHelpCyclesTitle : t.leaderboardHelpCyclesTitle}
              </p>
            </div>
            <p className="mt-2 text-[13px] leading-relaxed text-foreground/70">
              {referral ? t.leaderboardReferralHelpBody : t.leaderboardHelpBody}
            </p>
          </div>

          <Button
            type="button"
            className="w-full"
            onClick={() => {
              onClose();
              router.push(referral ? "/referral" : "/stars");
            }}
          >
            {referral ? (
              <UsersThree className="h-[18px] w-[18px]" weight="fill" aria-hidden />
            ) : (
              <StarIcon className="h-[18px] w-[18px]" color="currentColor" />
            )}
            {referral ? t.leaderboardReferralHelpCta : fillHelp(t.leaderboardHelpCta, productVars)}
          </Button>
        </div>
      </div>
    </ActionSheet>
  );
}