"use client";

import { ClockCounterClockwise, Crown, Cube, Gift } from "@phosphor-icons/react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import {
  NftCatalogToolbar,
  type NftCatalogFacets,
  type NftCatalogFilters,
} from "@/components/nfts/nft-catalog-toolbar";
import { InventoryDepositSheet } from "@/components/inventory/inventory-deposit-sheet";
import {
  InventoryHistoryCard,
  InventoryHistoryDetailSheet,
} from "@/components/inventory/inventory-history-card";
import type { InventoryDepositInfo } from "@/lib/inventory-deposit";
import type { InventoryGiftItem, InventoryGiftsPage } from "@/lib/inventory-gifts";
import type { InventoryPremiumGrant, InventoryPremiumPage } from "@/lib/inventory-premium";
import { premiumPeriodLabel } from "@/lib/i18n";
import type { InventoryHistoryEvent } from "@/lib/inventory-history-ui";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { LocalizedLink } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { UnderlineTabNav } from "@/components/ui/underline-tab-nav";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { INVENTORY_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";
import {
  mapNftFacetsPayload,
  nftPreviewProxyUrl,
  nftRouteId,
  type NftFacetsPayload,
  type NftListing,
  type NftsPage,
} from "@/lib/nfts";
import { fetchQueryCache, writeQueryCache } from "@/lib/query-cache";
import { seedInventoryDetailCache } from "@/lib/warm-app-data";
import { warmImageUrl, warmImageUrls } from "@/lib/warm-media";

export type InventoryTab = "owned" | "gifts" | "premium" | "history";

type DepositInfo = InventoryDepositInfo;
type HistoryPage = { items: InventoryHistoryEvent[]; total: number };
type GiftsPage = InventoryGiftsPage;

const PAGE_SIZE = 12;
const FACETS_KEY = "inventory:facets:v1";
const DEFAULT_FILTERS: NftCatalogFilters = {
  q: "",
  sort: "mix",
  collection: [],
  model: [],
  backdrop: [],
  symbol: [],
};

function csv(values: string[]) {
  return values.filter(Boolean).join(",");
}

export function InventoryTabPage({ tab }: { tab: InventoryTab }) {
  const { locale, user, publicConfig, refreshMe } = useAuth();
  const router = useRouter();
  const t = dictionaries[locale];
  const nftEnabled = Boolean(publicConfig?.nft_inventory_enabled);
  const premiumTabUnlocked = Boolean(user?.inventory_premium_unlocked);
  const [filters, setFilters] = useState<NftCatalogFilters>(DEFAULT_FILTERS);
  const [debouncedQ, setDebouncedQ] = useState("");
  const [facets, setFacets] = useState<NftCatalogFacets>({
    collections: [],
    models: [],
    backdrops: [],
    symbols: [],
  });
  const [facetsReady, setFacetsReady] = useState(false);
  const [depositOpen, setDepositOpen] = useState(false);
  const [deposit, setDeposit] = useState<DepositInfo | null>(null);
  const [depositLoading, setDepositLoading] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQ(filters.q.trim()), 280);
    return () => window.clearTimeout(timer);
  }, [filters.q]);

  useEffect(() => {
    if (nftEnabled) return;
    if (tab === "owned") {
      router.replace("/inventory/gifts");
    }
  }, [nftEnabled, router, tab]);

  useEffect(() => {
    if (premiumTabUnlocked || tab !== "premium") return;
    router.replace("/inventory/gifts");
  }, [premiumTabUnlocked, router, tab]);

  useEffect(() => {
    if (!(tab === "owned" && nftEnabled)) return;
    let cancelled = false;
    void fetchQueryCache(FACETS_KEY, async () => {
      const payload = await apiFetch<NftFacetsPayload>("/inventory/facets");
      return mapNftFacetsPayload(payload);
    })
      .then((value) => {
        if (!cancelled) setFacets(value);
      })
      .finally(() => {
        if (!cancelled) setFacetsReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [nftEnabled, tab]);

  const queryFilters = useMemo(() => ({ ...filters, q: debouncedQ }), [filters, debouncedQ]);
  const ownedKey = useMemo(
    () =>
      [
        "inventory:list",
        queryFilters.sort,
        queryFilters.q.toLowerCase(),
        csv(queryFilters.collection),
        csv(queryFilters.model),
        csv(queryFilters.backdrop),
        csv(queryFilters.symbol),
      ].join(":"),
    [queryFilters],
  );

  const fetchOwnedPage = useCallback(
    async (page: number, pageSize: number) => {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
        sort: queryFilters.sort,
      });
      if (queryFilters.q) params.set("q", queryFilters.q);
      for (const key of ["collection", "model", "backdrop", "symbol"] as const) {
        const value = csv(queryFilters[key]);
        if (value) params.set(key, value);
      }
      const data = await apiFetch<NftsPage>(`/inventory?${params.toString()}`);
      return { items: data.items || [], total: Number(data.total) || 0 };
    },
    [queryFilters],
  );

  const fetchHistoryPage = useCallback(async (page: number, pageSize: number) => {
    const data = await apiFetch<HistoryPage>(
      `/inventory/history?page=${page}&page_size=${pageSize}`,
    );
    return { items: data.items || [], total: Number(data.total) || 0 };
  }, []);

  const fetchGiftsPage = useCallback(async (page: number, pageSize: number) => {
    const data = await apiFetch<GiftsPage>(
      `/inventory/gifts?page=${page}&page_size=${pageSize}`,
    );
    return { items: data.items || [], total: Number(data.total) || 0 };
  }, []);

  const fetchPremiumPage = useCallback(async (page: number, pageSize: number) => {
    const data = await apiFetch<InventoryPremiumPage>(
      `/inventory/premium?page=${page}&page_size=${pageSize}`,
    );
    return { items: data.items || [], total: Number(data.total) || 0 };
  }, []);

  const showGifts = tab === "gifts";
  const showPremium = tab === "premium";
  const showOwned = tab === "owned" && nftEnabled;
  const showHistory = tab === "history";

  const owned = useInfinitePagedQuery<NftListing>({
    key: showOwned ? ownedKey : null,
    pageSize: PAGE_SIZE,
    staleMs: 3 * 60 * 60_000,
    fetchPage: fetchOwnedPage,
    getItemId: nftRouteId,
  });

  const gifts = useInfinitePagedQuery<InventoryGiftItem>({
    key: showGifts ? "inventory:gifts" : null,
    pageSize: 24,
    staleMs: 60_000,
    fetchPage: fetchGiftsPage,
    getItemId: (item) => item.id,
  });
  const premium = useInfinitePagedQuery<InventoryPremiumGrant>({
    key: showPremium ? "inventory:premium" : null,
    pageSize: 24,
    staleMs: 60_000,
    fetchPage: fetchPremiumPage,
    getItemId: (item) => item.id,
  });
  const history = useInfinitePagedQuery<InventoryHistoryEvent>({
    key: showHistory ? "inventory:history" : null,
    pageSize: 20,
    staleMs: 60_000,
    fetchPage: fetchHistoryPage,
    getItemId: (item) => item.id,
  });
  const activeQuery = showOwned
    ? owned
    : showHistory
      ? history
      : showPremium
        ? premium
        : gifts;

  useDomainEventReload(
    INVENTORY_DOMAIN_EVENTS,
    () => {
      void activeQuery.reload();
      if (!user?.inventory_premium_unlocked) void refreshMe();
    },
    {
      scope: "inventory",
      debounceMs: 180,
      invalidatePrefix: showOwned
        ? "inventory:"
        : showHistory
          ? "inventory:history"
          : showPremium
            ? "inventory:premium"
            : "inventory:gifts",
    },
  );

  useEffect(() => {
    if (activeQuery.error) showApiErrorToast(activeQuery.error, locale);
  }, [activeQuery.error, locale]);

  const onboardingPage = showOwned
    ? "/inventory/owned"
    : showHistory
      ? "/inventory/history"
      : showPremium
        ? "/inventory/premium"
        : "/inventory/gifts";
  const onboardingLoading = showOwned
    ? owned.loading
    : showHistory
      ? history.loading
      : showPremium
        ? premium.loading
        : gifts.loading;
  const onboardingEmpty = showOwned
    ? !owned.loading && owned.items.length === 0
    : showHistory
      ? !history.loading && history.items.length === 0
      : showPremium
        ? !premium.loading && premium.items.length === 0
        : !gifts.loading && gifts.items.length === 0;

  usePageOnboardingReady(onboardingPage, !onboardingLoading, { emptyList: onboardingEmpty });

  useEffect(() => {
    if (tab !== "owned" || owned.items.length === 0) return;
    warmImageUrls(owned.items.map((item) => nftPreviewProxyUrl(nftRouteId(item))), PAGE_SIZE);
  }, [owned.items, tab]);

  const openDeposit = useCallback(() => {
    setDepositOpen(true);
    if (deposit?.username) return;
    setDepositLoading(true);
    void apiFetch<DepositInfo>("/inventory/deposit-info")
      .then(setDeposit)
      .catch((err) => showApiErrorToast(err, locale))
      .finally(() => setDepositLoading(false));
  }, [deposit?.username, locale]);

  useBottomCta({
    enabled: showOwned,
    label: t.inventoryAddGift,
    onClick: openDeposit,
  });

  const tabItems = useMemo(() => {
    const core = [{ id: "gifts", href: "/inventory/gifts", label: t.inventoryTabGifts }];
    if (premiumTabUnlocked) {
      core.push({
        id: "premium",
        href: "/inventory/premium",
        label: t.inventoryTabPremium,
      });
    }
    core.push({
      id: "history",
      href: "/inventory/history",
      label: t.inventoryTabHistory,
    });
    if (!nftEnabled) return core;
    return [{ id: "owned", href: "/inventory/owned", label: t.inventoryTabOwned }, ...core];
  }, [
    nftEnabled,
    premiumTabUnlocked,
    t.inventoryTabGifts,
    t.inventoryTabHistory,
    t.inventoryTabOwned,
    t.inventoryTabPremium,
  ]);

  return (
    <>
      <PageContainer className="flex min-h-0 flex-1 flex-col gap-3 !pt-0">
        {tabItems.length > 1 ? (
          <div data-onboard="inventory-tabs">
            <UnderlineTabNav
              ariaLabel={t.inventoryTitle}
              activeId={tab}
              items={tabItems}
            />
          </div>
        ) : null}
        {showOwned ? (
          <OwnedInventory
            items={owned.items}
            loading={owned.loading}
            loadingMore={owned.loadingMore}
            hasMore={owned.hasMore}
            sentinelRef={owned.sentinelRef}
            filters={filters}
            facets={facets}
            facetsReady={facetsReady}
            userId={user?.id}
            onFiltersChange={(patch) => setFilters((prev) => ({ ...prev, ...patch }))}
          />
        ) : showHistory ? (
          <InventoryHistory
            items={history.items}
            loading={history.loading}
            loadingMore={history.loadingMore}
            hasMore={history.hasMore}
            sentinelRef={history.sentinelRef}
          />
        ) : showPremium ? (
          <OwnedPremium
            items={premium.items}
            loading={premium.loading}
            loadingMore={premium.loadingMore}
            hasMore={premium.hasMore}
            sentinelRef={premium.sentinelRef}
            emptyLabel={t.inventoryPremiumEmpty}
          />
        ) : (
          <OwnedGifts
            items={gifts.items}
            loading={gifts.loading}
            loadingMore={gifts.loadingMore}
            hasMore={gifts.hasMore}
            sentinelRef={gifts.sentinelRef}
            emptyLabel={t.inventoryGiftsEmpty}
          />
        )}
      </PageContainer>

      <InventoryDepositSheet
        open={depositOpen}
        onClose={() => setDepositOpen(false)}
        locale={locale}
        username={deposit?.username}
        giftGuideImages={deposit?.gift_guide_images}
        loading={depositLoading}
        onboardingReady={!depositLoading && Boolean(deposit?.username)}
      />
    </>
  );
}

function OwnedInventory({
  items,
  loading,
  loadingMore,
  hasMore,
  sentinelRef,
  filters,
  facets,
  facetsReady,
  userId,
  onFiltersChange,
}: {
  items: NftListing[];
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  sentinelRef: (node: HTMLDivElement | null) => void;
  filters: NftCatalogFilters;
  facets: NftCatalogFacets;
  facetsReady: boolean;
  userId?: number | null;
  onFiltersChange: (patch: Partial<NftCatalogFilters>) => void;
}) {
  const { locale } = useAuth();
  const t = dictionaries[locale];

  return (
    <>
      <NftCatalogToolbar
        t={t}
        filters={filters}
        facets={facets}
        facetsLoading={!facetsReady}
        onChange={onFiltersChange}
      />
      {loading && items.length === 0 ? (
        <InventoryGridSkeleton />
      ) : items.length === 0 ? (
        <InventoryEmpty icon={<Cube size={34} weight="duotone" />} copy={t.inventoryEmpty} />
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
          {items.map((nft, index) => (
            <InventoryCard
              key={nftRouteId(nft)}
              nft={nft}
              userId={userId}
              onboard={index === 0}
            />
          ))}
          {loadingMore ? (
            <>
              <Skeleton className="aspect-square rounded-[14px]" />
              <Skeleton className="aspect-square rounded-[14px]" />
            </>
          ) : null}
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
        </div>
      )}
    </>
  );
}

function OwnedPremium({
  items,
  loading,
  loadingMore,
  hasMore,
  sentinelRef,
  emptyLabel,
}: {
  items: InventoryPremiumGrant[];
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  sentinelRef: (node: HTMLDivElement | null) => void;
  emptyLabel: string;
}) {
  const { locale } = useAuth();
  const t = dictionaries[locale];

  if (loading && items.length === 0) {
    return (
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="aspect-[4/3] rounded-[14px]" />
        ))}
      </div>
    );
  }
  if (!loading && items.length === 0) {
    return <InventoryEmpty icon={<Crown size={34} weight="duotone" />} copy={emptyLabel} />;
  }

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {items.map((item) => (
        <PremiumGrantCard
          key={item.id}
          item={item}
          label={premiumPeriodLabel(t, item.premium_months)}
          sourceLabel={item.source === "prize" ? t.productPremium : item.source}
        />
      ))}
      {loadingMore ? <Skeleton className="aspect-[4/3] rounded-[14px]" /> : null}
      <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
    </div>
  );
}

function PremiumGrantCard({
  item,
  label,
  sourceLabel,
}: {
  item: InventoryPremiumGrant;
  label: string;
  sourceLabel: string;
}) {
  return (
    <article
      className={cn(
        "flex flex-col overflow-hidden rounded-[14px] bg-surface p-4",
        item.status === "redeeming" && "opacity-80",
      )}
    >
      <span
        className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-surface-elevated text-primary"
        aria-hidden
      >
        <Crown size={26} weight="fill" />
      </span>
      <p className="truncate text-sm font-semibold text-foreground">{label}</p>
      <p className="mt-1 text-[11px] font-medium text-muted-foreground">{sourceLabel}</p>
    </article>
  );
}

function OwnedGifts({
  items,
  loading,
  loadingMore,
  hasMore,
  sentinelRef,
  emptyLabel,
}: {
  items: InventoryGiftItem[];
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  sentinelRef: (node: HTMLDivElement | null) => void;
  emptyLabel: string;
}) {
  return (
    <>
      {loading && items.length === 0 ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="aspect-[5/6] w-full rounded-[14px]" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <InventoryEmpty icon={<Gift size={34} weight="duotone" />} copy={emptyLabel} />
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
          {items.map((item) => (
            <InventoryGiftCard key={item.id} item={item} />
          ))}
          {loadingMore ? (
            <>
              <Skeleton className="aspect-[5/6] w-full rounded-[14px]" />
              <Skeleton className="aspect-[5/6] w-full rounded-[14px]" />
            </>
          ) : null}
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
        </div>
      )}
    </>
  );
}

/** Same chrome as catalog `/gifts` — inventory shows stars instead of fiat price. */
function InventoryGiftCard({ item }: { item: InventoryGiftItem }) {
  const thumb = ensureHttpsMediaUrl(item.thumb_url) || ensureHttpsMediaUrl(item.preview_url) || "";
  const preview = ensureHttpsMediaUrl(item.preview_url) || thumb;
  const imageSrcSet =
    thumb && preview && thumb !== preview ? `${thumb} 128w, ${preview} 512w` : undefined;

  return (
    <LocalizedLink
      href={`/inventory/gifts/${encodeURIComponent(item.id)}`}
      prefetch
      onPointerEnter={() => writeQueryCache(`inventory:gift:${item.id}`, item)}
      onFocus={() => writeQueryCache(`inventory:gift:${item.id}`, item)}
      className={cn(
        "flex aspect-[5/6] flex-col items-center justify-center gap-2 rounded-[14px] bg-surface p-3 lg:gap-3 lg:p-4",
        "transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <div className="flex min-h-0 w-full flex-1 items-center justify-center">
        <CatalogMediaImage
          src={preview}
          fallbackSrc={thumb}
          srcSet={imageSrcSet}
          sizes="(min-width: 1024px) 170px, 34vw"
          variant="gift"
          fit="contain"
          surface={false}
          className="aspect-square h-auto w-[68%] rounded-lg bg-transparent"
          loading="lazy"
        />
      </div>
      <div className="flex w-full flex-col items-center gap-0.5 text-center lg:gap-1">
        <span className="w-full truncate text-xs font-medium text-muted-foreground lg:text-sm">
          {item.title}
        </span>
        <span className="text-sm font-semibold tabular-nums text-foreground lg:text-base">
          {item.star_count} ★
        </span>
      </div>
    </LocalizedLink>
  );
}

function InventoryHistory({
  items,
  loading,
  loadingMore,
  hasMore,
  sentinelRef,
}: {
  items: InventoryHistoryEvent[];
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  sentinelRef: (node: HTMLDivElement | null) => void;
}) {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const [selectedEvent, setSelectedEvent] = useState<InventoryHistoryEvent | null>(null);

  if (loading && items.length === 0) {
    return (
      <div className="flex flex-col gap-2">
        {Array.from({ length: 5 }).map((_, i) => (
          <Skeleton key={i} className="h-[72px] w-full rounded-full" />
        ))}
      </div>
    );
  }
  if (items.length === 0) {
    return <InventoryEmpty icon={<ClockCounterClockwise size={34} weight="duotone" />} copy={t.inventoryHistoryEmpty} />;
  }
  return (
    <>
      <div className="flex flex-col gap-2">
        {items.map((event, index) => (
          <div key={event.id} data-onboard={index === 0 ? "inventory-history-card" : undefined}>
            <InventoryHistoryCard
              event={event}
              t={t}
              locale={locale}
              onOpen={() => setSelectedEvent(event)}
            />
          </div>
        ))}
        <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
        {loadingMore ? <Skeleton className="h-[72px] w-full rounded-full" /> : null}
      </div>
      <InventoryHistoryDetailSheet
        event={selectedEvent}
        open={selectedEvent != null}
        onClose={() => setSelectedEvent(null)}
        t={t}
        locale={locale}
        timezone={user?.timezone}
      />
    </>
  );
}

function InventoryCard({
  nft,
  userId,
  onboard = false,
}: {
  nft: NftListing;
  userId?: number | null;
  onboard?: boolean;
}) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const id = nftRouteId(nft);
  const listed = nft.status === "listed";
  const href = `/inventory/${encodeURIComponent(id)}`;

  const warmDetail = () => {
    warmImageUrl(nftPreviewProxyUrl(id));
    seedInventoryDetailCache(nft, { userId });
  };

  return (
    <LocalizedLink
      href={href}
      prefetch
      data-onboard={onboard ? "inventory-card" : undefined}
      onPointerEnter={warmDetail}
      onFocus={warmDetail}
      className={cn(
        "group flex flex-col overflow-hidden rounded-[14px] bg-surface transition hover:bg-surface-hover",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <CatalogMediaImage
        src={nftPreviewProxyUrl(id)}
        variant="nft"
        fit="cover"
        className="aspect-square w-full"
        loading="lazy"
      />
      <div className="flex flex-col gap-2 p-2.5">
        <span className="truncate text-sm font-medium text-foreground">{nft.name}</span>
        <span
          className={cn(
            "flex h-9 w-full shrink-0 items-center justify-center rounded-full text-xs font-semibold",
            listed
              ? "bg-surface-elevated text-muted-foreground"
              : "bg-primary text-primary-foreground",
          )}
          aria-hidden
        >
          {listed ? t.inventoryListed : t.inventoryList}
        </span>
      </div>
    </LocalizedLink>
  );
}

function InventoryGridSkeleton() {
  return <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="aspect-square rounded-[14px]" />)}</div>;
}

function InventoryEmpty({ icon, copy }: { icon: React.ReactNode; copy: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
      <span className="flex h-16 w-16 items-center justify-center rounded-full bg-primary/15 text-primary">{icon}</span>
      <p className="text-center text-sm text-muted-foreground">{copy}</p>
    </div>
  );
}
