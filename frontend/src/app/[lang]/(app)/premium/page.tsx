"use client";

import { BuyPremiumForm } from "@/components/home/buy-premium-form";
import { PageContainer } from "@/components/layout/page-section";
import { BuyFormSkeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import type { Asset } from "@/lib/orders";

type AssetsPayload = { items: Asset[] };

export default function PremiumBuyPage() {
  const assetsQuery = useCachedQuery<AssetsPayload>("home:assets", async () => {
    return apiFetch<AssetsPayload>("/assets");
  });

  const assets = assetsQuery.data?.items ?? [];
  const loading = assetsQuery.loading && assets.length === 0;
  usePageOnboardingReady("/premium", !loading);

  return (
    <PageContainer maxWidth="buy-form" className="flex flex-col gap-[var(--space-section)]">
      {loading ? <BuyFormSkeleton /> : <BuyPremiumForm assets={assets} />}
    </PageContainer>
  );
}
