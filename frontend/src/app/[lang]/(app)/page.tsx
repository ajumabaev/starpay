"use client";

import { BuyTonForm } from "@/components/home/buy-ton-form";
import { PageContainer } from "@/components/layout/page-section";
import { BuyFormSkeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import type { Asset } from "@/lib/orders";

type AssetsPayload = { items: Asset[] };

export default function HomePage() {
  const { data, loading } = useCachedQuery<AssetsPayload>("home:assets", async () => {
    return apiFetch<AssetsPayload>("/assets");
  });

  const assets = data?.items ?? [];

  return (
    <PageContainer className="flex flex-col gap-[var(--space-section)]">
      {loading && assets.length === 0 ? <BuyFormSkeleton /> : <BuyTonForm assets={assets} />}
    </PageContainer>
  );
}
