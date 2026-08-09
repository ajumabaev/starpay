"use client";

import { Cube } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { LocalizedLink } from "@/components/ui/localized-link";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import { dictionaries } from "@/lib/i18n";
import { type NftListing, type NftsPage, nftPreviewProxyUrl, nftRouteId } from "@/lib/nfts";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";

const NFTS_PAGE_SIZE = 12;

export default function NftsPage() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const priceUserKey = user?.id != null ? String(user.id) : "anon";

  const listKey = useMemo(() => `nfts:list:mix:${priceUserKey}`, [priceUserKey]);

  const fetchPage = useCallback(async (page: number, pageSize: number) => {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
      sort: "mix",
    });
    const data = await apiFetch<NftsPage>(`/nfts?${params.toString()}`);
    return { items: data.items ?? [], total: Number(data.total) || 0 };
  }, []);

    const { items, loading, loadingMore, hasMore, error, sentinelRef } =
    useInfinitePagedQuery<NftListing>({
      key: listKey,
      pageSize: NFTS_PAGE_SIZE,
      // Align with backend soft-fresh window (~90s) so remounts don't re-hit Telethon.
      staleMs: 90_000,
      fetchPage,
      getItemId: (n) => n.slug || n.address || n.id || "",
    });

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      {loading && items.length === 0 ? (
        <div className="grid grid-cols-2 gap-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="aspect-square w-full rounded-[14px]" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <Cube size={34} weight="duotone" />
          </span>
          <p className="text-center text-sm text-muted-foreground">{t.nftsEmpty}</p>
        </div>
      ) : (
        <div className="relative">
          <div className="grid grid-cols-2 gap-3">
            {items.map((nft) => (
              <NftCard key={nftRouteId(nft)} nft={nft} />
            ))}
            {loadingMore ? (
              <>
                <Skeleton className="aspect-square w-full rounded-[14px]" />
                <Skeleton className="aspect-square w-full rounded-[14px]" />
              </>
            ) : null}
          </div>
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
        </div>
      )}
    </PageContainer>
  );
}

function NftCard({ nft }: { nft: NftListing }) {
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const price =
    nft.amount_fiat != null
      ? formatUzsAsDisplay(nft.amount_fiat, currencyId, publicConfig)
      : null;
  const id = nftRouteId(nft);
  // Proxy-first: Fragment CDN is blocked in Telegram WebView.
  const cdn = (nft.preview_url || nft.image_url || nft.thumb_url || "").trim();
  const proxy = nftPreviewProxyUrl(id);
  const href = `/nfts/${encodeURIComponent(id)}`;

  return (
    <LocalizedLink
      href={href}
      prefetch
      className={cn(
        "group flex flex-col overflow-hidden rounded-[14px] bg-surface",
        "transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <CatalogMediaImage
        src={proxy || cdn}
        fallbackSrc={proxy && cdn ? cdn : undefined}
        variant="nft"
        fit="cover"
        className="aspect-square w-full"
        loading="lazy"
      />
      <div className="flex flex-col gap-0.5 p-2.5">
        <span className="truncate text-sm font-medium text-foreground">{nft.name}</span>
        {price ? (
          <span className="mt-0.5 text-sm font-semibold tabular-nums text-foreground">{price}</span>
        ) : (
          <Skeleton className="mt-0.5 h-4 w-16" />
        )}
      </div>
    </LocalizedLink>
  );
}
