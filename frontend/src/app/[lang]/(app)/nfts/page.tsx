"use client";

import { Cube } from "@phosphor-icons/react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  NftCatalogToolbar,
  type NftCatalogFacets,
  type NftCatalogFilters,
  type NftSortId,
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
  NFT_FACETS_CACHE_KEY,
  mapNftFacetsPayload,
  nftLottieProxyUrl,
  nftPreviewProxyUrl,
  nftRouteId,
  type NftFacetsPayload,
} from "@/lib/nfts";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { extractImageEdgeColor } from "@/lib/image-edge-color";
import { warmImageUrl, warmImageUrls, warmLottieUrl } from "@/lib/warm-media";
import { seedNftDetailCache } from "@/lib/warm-app-data";
import {
  consumeNftsListReturnPending,
  isNftsListReturnPending,
  markNftsListReturnPending,
  nftCatalogAnchorId,
  readNftsListFilters,
  readNftsListScroll,
  restoreNftsListScroll,
  saveNftsListFilters,
  saveNftsListScroll,
} from "@/lib/nfts-scroll";
import { fetchQueryCache, peekQueryCache, writeQueryCache } from "@/lib/query-cache";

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

function hydrateFiltersFromSession(): NftCatalogFilters {
  if (typeof window === "undefined") return DEFAULT_FILTERS;
  const saved = readNftsListFilters();
  if (!saved) return DEFAULT_FILTERS;
  return {
    q: saved.q,
    sort: (saved.sort as NftSortId) || "mix",
    collection: saved.collection,
    model: saved.model,
    backdrop: saved.backdrop,
    symbol: saved.symbol,
  };
}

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

  const [filters, setFilters] = useState<NftCatalogFilters>(hydrateFiltersFromSession);
  const [debouncedQ, setDebouncedQ] = useState(() => hydrateFiltersFromSession().q.trim());
  /** Hold load-more until scroll restore finishes — otherwise sentinel at top loads page 2. */
  const [scrollReady, setScrollReady] = useState(() => !isNftsListReturnPending());
  const restoreRanRef = useRef(false);
  const cachedFacets = peekQueryCache<NftCatalogFacets>(NFT_FACETS_CACHE_KEY);
  const [facets, setFacets] = useState<NftCatalogFacets>(
    () =>
      cachedFacets ?? {
        collections: [],
        models: [],
        backdrops: [],
        symbols: [],
      },
  );
  const [facetsReady, setFacetsReady] = useState(() => {
    const hit = cachedFacets;
    return Boolean(
      hit &&
        (hit.collections.length ||
          hit.models.length ||
          hit.backdrops.length ||
          hit.symbols.length),
    );
  });

  useEffect(() => {
    const handle = window.setTimeout(() => {
      setDebouncedQ(filters.q.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [filters.q]);

  // Keep filter snapshot for detail → list remount (page state is otherwise lost).
  useEffect(() => {
    saveNftsListFilters(filters);
  }, [filters]);

  // Facets must not wait on list pagination — list cache hits skip fetchPage entirely.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const data = await fetchQueryCache(NFT_FACETS_CACHE_KEY, async () => {
          const payload = await apiFetch<NftFacetsPayload>("/nfts/facets");
          return mapNftFacetsPayload(payload);
        });
        if (cancelled) return;
        setFacets(data);
        setFacetsReady(true);
        writeQueryCache(NFT_FACETS_CACHE_KEY, data);
      } catch {
        if (!cancelled) setFacetsReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const queryFilters = useMemo(
    () => ({ ...filters, q: debouncedQ }),
    [filters, debouncedQ],
  );

  const browsingDefault = !filtersActive(queryFilters);
  const searchPending = filters.q.trim() !== debouncedQ;

  const listKey = useMemo(() => {
    if (browsingDefault) return `nfts:list:mix:${priceUserKey}`;
    const parts = [
      "nfts:list:v4",
      priceUserKey,
      queryFilters.sort,
      queryFilters.q.toLowerCase(),
      joinCsv(queryFilters.collection),
      joinCsv(queryFilters.model),
      joinCsv(queryFilters.backdrop),
      joinCsv(queryFilters.symbol),
    ];
    return parts.filter(Boolean).join(":");
  }, [browsingDefault, priceUserKey, queryFilters]);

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
        const mapped = mapNftFacetsPayload({
          collections: data.facets.collections?.length
            ? data.facets.collections
            : data.collections || [],
          models: data.facets.models || [],
          backdrops: data.facets.backdrops || [],
          symbols: data.facets.symbols || [],
        });
        setFacets(mapped);
        setFacetsReady(true);
        writeQueryCache(NFT_FACETS_CACHE_KEY, mapped);
      }
      return { items: data.items ?? [], total: Number(data.total) || 0 };
    },
    [queryFilters],
  );

  const { items, loading, loadingMore, hasMore, error, sentinelRef } =
    useInfinitePagedQuery<NftListing>({
      key: listKey,
      pageSize: NFTS_PAGE_SIZE,
      // Backend sticky order is per filter/search/sort context — keep FE pages too.
      staleMs: NFTS_LIST_STALE_MS,
      refetchOnMount: false,
      fetchPage,
      getItemId: (n) => n.slug || n.address || n.id || "",
    });

  // Remount after detail: restore once rows exist (anchor + pixel). Do not cancel on scrollReady.
  useLayoutEffect(() => {
    if (restoreRanRef.current) return;
    if (!isNftsListReturnPending() && scrollReady) return;
    if (loading && items.length === 0) return;

    const saved = readNftsListScroll();
    consumeNftsListReturnPending();
    restoreRanRef.current = true;

    if (!saved || (saved.windowY <= 0 && saved.mainY <= 0 && !saved.anchorId)) {
      setScrollReady(true);
      return;
    }

    const stop = restoreNftsListScroll(saved);
    // Enable load-more after restore window; keep restore running (no cleanup cancel).
    const done = window.setTimeout(() => setScrollReady(true), 600);
    return () => {
      window.clearTimeout(done);
      // Only abort if unmounting mid-restore (navigating away).
      stop();
    };
    // Boolean length: ignore loadMore growth so we don't cancel mid-restore.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- restore once per remount
  }, [items.length > 0, loading]);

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

  const showSkeleton = loading || searchPending;
  // Keep prior grid while debouncing search; skeleton only when the active query has no rows yet.
  const showEmpty = !showSkeleton && items.length === 0;
  const emptyText = filtersActive(queryFilters) ? t.nftsNoResults : t.nftsEmpty;

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      <NftCatalogToolbar
        t={t}
        filters={filters}
        facets={facets}
        facetsLoading={!facetsReady}
        onChange={onFiltersChange}
      />

      {showSkeleton && items.length === 0 ? (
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
            {loadingMore || (showSkeleton && items.length > 0) ? (
              <>
                <Skeleton className="aspect-square w-full rounded-[14px]" />
                <Skeleton className="aspect-square w-full rounded-[14px]" />
              </>
            ) : null}
          </div>
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore && scrollReady} />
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
  const anchorId = id ? nftCatalogAnchorId(id) : "";
  const cdn = (nft.preview_url || nft.image_url || nft.thumb_url || "").trim();
  const proxy = nftPreviewProxyUrl(id);
  const href = `/nfts/${encodeURIComponent(id)}`;

  const warmDetail = () => {
    saveNftsListScroll(anchorId || undefined);
    warmImageUrl(proxy || cdn);
    warmImageUrl(nftPreviewProxyUrl(id, { size: "large" }));
    if (id) warmLottieUrl(nftLottieProxyUrl(id));
    seedNftDetailCache(nft, { userId });
    if (proxy) void extractImageEdgeColor(proxy, { key: id });
  };

  return (
    <LocalizedLink
      id={anchorId || undefined}
      href={href}
      prefetch
      onPointerEnter={warmDetail}
      onFocus={warmDetail}
      onClick={() => {
        saveNftsListScroll(anchorId || undefined);
        markNftsListReturnPending();
      }}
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
