"use client";

import { LandingFeatures } from "@/components/landing/landing-features";
import { LandingPricing } from "@/components/landing/landing-pricing";
import { LandingSteps } from "@/components/landing/landing-steps";
import { LandingFooter } from "@/components/landing/landing-footer";
import { LandingHeader } from "@/components/landing/landing-header";
import { LandingHero } from "@/components/landing/landing-hero";
import { cn } from "@/lib/cn";
import { landingShopUrl } from "@/lib/landing-urls";
import type { Locale } from "@/lib/i18n";

export function ExternalLandingPage({
  locale,
  botUsername,
  communityUrl,
  supportUrl,
  usdUzsRate,
  starsVolumeDiscounts,
}: {
  locale: Locale;
  botUsername?: string | null;
  communityUrl?: string | null;
  supportUrl?: string | null;
  usdUzsRate?: string | null;
  starsVolumeDiscounts?: { min_qty: number; percent: string | number }[];
}) {
  const shopUrl = landingShopUrl(botUsername);

  return (
    <div
      className={cn(
        "landing-shell min-h-dvh w-full overflow-x-clip bg-background text-foreground md:overflow-x-visible",
      )}
    >
      <LandingHeader locale={locale} shopUrl={shopUrl} />
      <LandingHero locale={locale} shopUrl={shopUrl} />
      <LandingFeatures locale={locale} />
      <LandingSteps locale={locale} />
      <LandingPricing
        locale={locale}
        shopUrl={shopUrl}
        usdUzsRate={usdUzsRate}
        starsVolumeDiscounts={starsVolumeDiscounts}
      />
      <LandingFooter
        locale={locale}
        botUsername={botUsername}
        communityUrl={communityUrl}
        supportUrl={supportUrl}
      />
    </div>
  );
}