"use client";

import { ExternalLandingPage } from "@/components/landing/external-landing-page";
import { useAuth } from "@/components/auth-provider";
import { useLocaleContext } from "@/components/locale-provider";

export default function MarketingLandingPage() {
  const { locale } = useLocaleContext();
  const { publicConfig } = useAuth();

  return (
    <ExternalLandingPage
      locale={locale}
      botUsername={publicConfig?.bot_username}
      communityUrl={publicConfig?.community_url}
      supportUrl={publicConfig?.support_url}
      usdUzsRate={publicConfig?.usd_uzs_rate}
      starsVolumeDiscounts={publicConfig?.stars_volume_discounts}
    />
  );
}