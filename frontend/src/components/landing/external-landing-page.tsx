"use client";

import { useAuth } from "@/components/auth-provider";
import { LandingFeatures } from "@/components/landing/landing-features";
import { LandingFooter } from "@/components/landing/landing-footer";
import { LandingHeader } from "@/components/landing/landing-header";
import { LandingHero } from "@/components/landing/landing-hero";
import { LandingPricing } from "@/components/landing/landing-pricing";
import { LandingSteps } from "@/components/landing/landing-steps";
import { useLocaleContext } from "@/components/locale-provider";
import { cn } from "@/lib/cn";
import type { LandingServerData } from "@/lib/landing-server-data";

/**
 * Marketing landing. `serverData` is the public-API snapshot rendered into the HTML;
 * live `publicConfig` (client fetch) takes over once the session boot has loaded it.
 */
export function ExternalLandingPage({ serverData }: { serverData: LandingServerData }) {
  const { locale } = useLocaleContext();
  const { publicConfig } = useAuth();
  const config = serverData.config;

  return (
    <div
      className={cn(
        "landing-shell min-h-dvh w-full overflow-x-clip bg-background text-foreground md:overflow-x-visible",
      )}
    >
      <LandingHeader locale={locale} />
      <main id="main">
        <LandingHero locale={locale} />
        <LandingFeatures locale={locale} />
        <LandingSteps locale={locale} />
        <LandingPricing
          locale={locale}
          usdUzsRate={publicConfig?.usd_uzs_rate ?? config?.usd_uzs_rate}
          starsVolumeDiscounts={publicConfig?.stars_volume_discounts ?? config?.stars_volume_discounts}
          serverData={serverData}
        />
      </main>
      <LandingFooter
        locale={locale}
        botUsername={publicConfig?.bot_username ?? config?.bot_username}
        communityUrl={publicConfig?.community_url ?? config?.community_url}
        supportUrl={publicConfig?.support_url ?? config?.support_url}
      />
    </div>
  );
}
