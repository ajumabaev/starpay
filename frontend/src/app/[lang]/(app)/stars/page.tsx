"use client";

import { BuyStarsForm } from "@/components/home/buy-stars-form";
import { PageContainer } from "@/components/layout/page-section";
import { BuyFormSkeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import type { Asset, StarsPackage } from "@/lib/orders";

type AssetsPayload = { items: Asset[] };
type PackagesPayload = { items: StarsPackage[] };

export default function StarsBuyPage() {
  const assetsQuery = useCachedQuery<AssetsPayload>("home:assets", async () => {
    return apiFetch<AssetsPayload>("/assets");
  });
  const packagesQuery = useCachedQuery<PackagesPayload>("home:packages", async () => {
    return apiFetch<PackagesPayload>("/packages");
  });

  const assets = assetsQuery.data?.items ?? [];
  const packages = packagesQuery.data?.items ?? [];
  const loading =
    (assetsQuery.loading && assets.length === 0) || (packagesQuery.loading && packages.length === 0);
  usePageOnboardingReady("/stars", !loading);

  return (
    <PageContainer maxWidth="buy-form" className="flex flex-col gap-[var(--space-section)]">
      {loading ? <BuyFormSkeleton /> : <BuyStarsForm assets={assets} packages={packages} />}
    </PageContainer>
  );
}
