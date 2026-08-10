"use client";

import { Cube } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  NftCatalogToolbar,
  type NftCatalogFacets,
  type NftCatalogFilters,
} from "@/components/nfts/nft-catalog-toolbar";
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
import {
  type NftListing,
  type NftsPage,
  nftLottieProxyUrl,
  nftPreviewProxyUrl,
  nftRouteId,
} from "@/lib/nfts";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { extractImageEdgeColor } from "@/lib/image-edge-color";
import { warmImageUrl, warmImageUrls, warmLottieUrl } from "@/lib/warm-media";
import { seedNftDetailCache } from "@/lib/warm-app-data";

const NFTS_PAGE_SIZE = 12;
const NFTS_WARM_LIMIT = 24;
/** Keep mix order + scrolled pages; backend sticky session is 3h. */
const NFTS_LIST_STALE_MS = 3 * 60 * 60 * 1000;
const SEARCH_DEBOUNCE_MS = 280;

const DEFAULT_FILTERS: NftCatalogFilters = {
  q: "",
  sort: "mix",
  collection: [],
  model: [],
  backdrop: [],
  symbol: [],
};

function joinCsv(values: string[]): string {
  return values.filter(Boolean).join(",");
}

function filtersActive(f: NftCatalogFilters): boolean {
  return Boolean(
    f.q.trim() ||
      f.collection.length ||
      f.model.length ||
      f.backdrop.length ||
      f.symbol.length ||
      f.sort !== "mix",
  );
}

export default function NftsPage() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const priceUserKey = user?.id != null ? String(user.id) : "anon";

  const [filters, setFilters] = useState<NftCatalogFilters>(DEFAULT_FILTERS);
  const [debouncedQ, setDebouncedQ] = useState("");
  const [facets, setFacets] = useState<NftCatalogFacets>({
    collections: [],
    models: [],
    backdrops: [],
    symbols: [],
  });
  const [facetsReady, setFacetsReady] = useState(false);
  const [expanding, setExpanding] = useState(false);
  const [expandTick, setExpandTick] = useState(0);

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedQ(filters.q.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [filters.q]);

  const queryFilters = useMemo(
    () => ({ ...filters, q: debouncedQ }),
    [filters, debouncedQ],
  );

  const browsingDefault = !filtersActive(queryFilters);

  const listKey = useMemo(() => {
    if (browsingDefault) return `nfts:list:mix:${priceUserKey}`;
    const parts = [
      "nfts:list:v3",
      priceUserKey,
      queryFilters.sort,
      queryFilters.q.toLowerCase(),
      joinCsv(queryFilters.collection),
      joinCsv(queryFilters.model),
      joinCsv(queryFilters.backdrop),
      joinCsv(queryFilters.symbol),
      expandTick > 0 ? `e${expandTick}` : "",
    ];
    return parts.filter(Boolean).join(":");
  }, [browsingDefault, priceUserKey, queryFilters, expandTick]);

  const fetchPage = useCallback(
    async (page: number, pageSize: number) => {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
        sort: queryFilters.sort,
      });
      if (queryFilters.q) params.set("q", queryFilters.q);
      const collection = joinCsv(queryFilters.collection);
      const model = joinCsv(queryFilters.model);
      const backdrop = joinCsv(queryFilters.backdrop);
      const symbol = joinCsv(queryFilters.symbol);
      if (collection) params.set("collection", collection);
      if (model) params.set("model", model);
      if (backdrop) params.set("backdrop", backdrop);
      if (symbol) params.set("symbol", symbol);
      const data = await apiFetch<NftsPage>(`/nfts?${params.toString()}`);
      if (data.facets) {
        setFacets({
          collections: (data.facets.collections?.length
            ? data.facets.collections
            : data.collections || []
          ).map((c) => ({ value: c.address, label: c.name || c.address })),
          models: (data.facets.models || []).map((m) => ({ value: m, label: m })),
          backdrops: (data.facets.backdrops || []).map((m) => ({ value: m, label: m })),
          symbols: (data.facets.symbols || []).map((m) => ({ value: m, label: m })),
        });
        setFacetsReady(true);
      } else if (data.collections?.length) {
        setFacets((prev) => ({
          ...prev,
          collections: data.collections.map((c) => ({
            value: c.address,
            label: c.name || c.address,
          })),
        }));
        setFacetsReady(true);
      } else {
        setFacetsReady(true);
      }
      setExpanding(Boolean(data.expanding));
      return { items: data.items ?? [], total: Number(data.total) || 0 };
    },
    [queryFilters],
  );

  const { items, loading, loadingMore, hasMore, error, sentinelRef } =
    useInfinitePagedQuery<NftListing>({
      key: listKey,
      pageSize: NFTS_PAGE_SIZE,
      staleMs: browsingDefault ? NFTS_LIST_STALE_MS : 45_000,
      refetchOnMount: !browsingDefault,
      fetchPage,
      getItemId: (n) => n.slug || n.address || n.id || "",
    });

  useEffect(() => {
    if (!expanding || !queryFilters.q) return;
    const t1 = window.setTimeout(() => setExpandTick((n) => n + 1), 3500);
    const t2 = window.setTimeout(() => {
      setExpandTick((n) => n + 1);
      setExpanding(false);
    }, 9000);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [expanding, queryFilters.q]);

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  useEffect(() => {
    if (!items.length) return;
    warmImageUrls(
      items.map((n) => {
        const id = nftRouteId(n);
        return id ? nftPreviewProxyUrl(id) : n.preview_url || n.image_url || n.thumb_url;
      }),
      NFTS_WARM_LIMIT,
    );
    for (const n of items.slice(0, NFTS_PAGE_SIZE)) {
      const id = nftRouteId(n);
      const proxy = id ? nftPreviewProxyUrl(id) : "";
      if (proxy) void extractImageEdgeColor(proxy, { key: id });
    }
  }, [items]);

  const onFiltersChange = useCallback((patch: Partial<NftCatalogFilters>) => {
    setFilters((prev) => ({ ...prev, ...patch }));
  }, []);

  const showEmpty = !loading && items.length === 0;
  const emptyText = filtersActive(queryFilters) ? t.nftsNoResults : t.nftsEmpty;

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      <NftCatalogToolbar
        t={t}
        filters={filters}
        facets={facets}
        facetsLoading={!facetsReady && loading}
        onChange={onFiltersChange}
      />

      {expanding && queryFilters.q ? (
        <p className="text-[11.5px] text-muted-foreground">{t.nftsSearchingMore}</p>
      ) : null}

      {loading && items.length === 0 ? (
        <div className="grid grid-cols-2 gap-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="aspect-square w-full rounded-[14px]" />
          ))}
        </div>
      ) : showEmpty ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <Cube size={34} weight="duotone" />
          </span>
          <p className="text-center text-sm text-muted-foreground">{emptyText}</p>
        </div>
      ) : (
        <div className="relative">
          <div className="grid grid-cols-2 gap-3">
            {items.map((nft) => (
              <NftCard key={nftRouteId(nft)} nft={nft} userId={user?.id} />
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

function NftCard({ nft, userId }: { nft: NftListing; userId?: number | null }) {
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const price =
    nft.amount_fiat != null
      ? formatUzsAsDisplay(nft.amount_fiat, currencyId, publicConfig)
      : null;
  const id = nftRouteId(nft);
  const cdn = (nft.preview_url || nft.image_url || nft.thumb_url || "").trim();
  const proxy = nftPreviewProxyUrl(id);
  const href = `/nfts/${encodeURIComponent(id)}`;

  const warmDetail = () => {
    warmImageUrl(proxy || cdn);
    warmImageUrl(nftPreviewProxyUrl(id, { size: "large" }));
    if (id) warmLottieUrl(nftLottieProxyUrl(id));
    seedNftDetailCache(nft, { userId });
    if (proxy) void extractImageEdgeColor(proxy, { key: id });
  };

  return (
    <LocalizedLink
      href={href}
      prefetch
      onPointerEnter={warmDetail}
      onFocus={warmDetail}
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
