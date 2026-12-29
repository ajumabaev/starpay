import { apiFetch } from "@/lib/api";
import type { RewardLedgerEntry } from "@/lib/balance";
import { fetchBalanceTopupQuote, fetchRewardLedger } from "@/lib/balance";
import type { TelegramGift } from "@/lib/gifts";
import type { NftFacetsPayload, NftListing, NftsPage } from "@/lib/nfts";
import { NFT_FACETS_CACHE_KEY, mapNftFacetsPayload } from "@/lib/nfts";
import type { Asset, Order, OrdersPage, Quote, StarsPackage } from "@/lib/orders";
import { fetchQueryCache, peekQueryCache, writeQueryCache } from "@/lib/query-cache";
import {
  balanceTopupQuoteCacheKey,
  giftsListCacheKey,
  PREMIUM_QUOTE_MONTHS,
  premiumQuoteCacheKey,
  starsQuoteCacheKey,
} from "@/lib/quote-cache";
import type { ReferralSummary, RewardsBalance } from "@/lib/rewards";
import type { SpendGiftsResponse } from "@/lib/spend-gifts";
import { readStoredThemeMode, resolveEffectiveTheme } from "@/lib/app-theme";
import {
  shopAnnouncementsCacheKey,
  shopAnnouncementsFetchPath,
} from "@/lib/hooks/use-shop-announcements";
import { getCurrentLocale } from "@/lib/locale-preference";
import {
  parseShopAnnouncementItems,
  warmShopAnnouncementImagesFromList,
  type ShopAnnouncementsPagedResponse,
} from "@/lib/shop-announcements";
import type { SubscriptionPlansResponse, SubscriptionsMe } from "@/lib/subscriptions";
import type { TasksPage } from "@/lib/tasks";

type AssetsPayload = { items: Asset[] };
type PackagesPayload = { items: StarsPackage[] };
type LeaderboardsPayload = {
  mode?: "periodic" | "prize";
  daily: unknown[];
  weekly: unknown[];
  monthly: unknown[];
  prize?: unknown;
};

const INVENTORY_OWNED_LIST_KEY = "inventory:list:mix::::";
const INVENTORY_FACETS_KEY = "inventory:facets:v1";
const BALANCE_LEDGER_ALL_KEY = "balance:ledger:all";

export type WarmAppDataOpts = {
  locale?: string;
  userId?: number | null;
  configVersion?: number | null;
  nftInventoryEnabled?: boolean;
};

function inventoryWarmEnabled(opts: WarmAppDataOpts): boolean {
  return opts.userId != null && Boolean(opts.nftInventoryEnabled);
}

function nftsListCacheKey(userId: number | null | undefined): string {
  const priceUserKey = userId != null ? String(userId) : "anon";
  return `nfts:list:mix:${priceUserKey}`;
}

/** Never clobber a scrolled NFT mix session with a fresh page-1 warm. */
function warmNftsListIfEmpty(userId: number | null | undefined): Promise<unknown> {
  const key = nftsListCacheKey(userId);
  const existing = peekQueryCache<{ items?: unknown[] }>(key);
  if (Array.isArray(existing?.items) && existing.items.length > 0) {
    return Promise.resolve(existing);
  }
  return fetchQueryCache(key, async () => {
    const data = await apiFetch<NftsPage>("/nfts?sort=mix&page=1&page_size=12");
    return {
      items: data.items ?? [],
      total: Number(data.total) || 0,
      page: 1,
    };
  });
}

/**
 * Home buy-flow warm — fire-and-forget after splash gate.
 * Pages use skeletons + useCachedQuery; this only pre-fills the query cache.
 */
function shopAnnouncementWarmAppearance(): "light" | "dark" {
  return resolveEffectiveTheme(readStoredThemeMode());
}

/** Silent cache warm after locale/theme change (banner refetches from cache). */
export function prefetchShopAnnouncements(locale?: string): void {
  void warmShopAnnouncementsForLocale(locale || getCurrentLocale()).catch(() => undefined);
}

function warmShopAnnouncementsForLocale(locale: string): Promise<unknown> {
  const appearance = shopAnnouncementWarmAppearance();
  const loc = (locale || getCurrentLocale()).slice(0, 2);
  return fetchQueryCache(shopAnnouncementsCacheKey(loc, appearance), () =>
    apiFetch<ShopAnnouncementsPagedResponse>(shopAnnouncementsFetchPath(loc, appearance)),
  ).then((data) => {
    warmShopAnnouncementImagesFromList(parseShopAnnouncementItems(data.items));
  });
}

/** First screen only: banners, star packages, and the two home cards. */
function warmHomeFirst(opts: WarmAppDataOpts = {}): void {
  const authed = opts.userId != null;
  void warmShopAnnouncementsForLocale(getCurrentLocale()).catch(() => undefined);
  void fetchQueryCache("home:packages", () => apiFetch<PackagesPayload>("/packages")).catch(
    () => undefined,
  );
  void fetchQueryCache("home:assets", () => apiFetch<AssetsPayload>("/assets")).catch(
    () => undefined,
  );
  if (!authed) return;
  void fetchQueryCache("referral:summary", () => apiFetch<ReferralSummary>("/referral")).catch(
    () => undefined,
  );
  void fetchQueryCache("spend-gifts:list", () => apiFetch<SpendGiftsResponse>("/spend-gifts")).catch(
    () => undefined,
  );
}

/** Quotes and account totals. After the shop has painted. */
function warmHomeSoon(opts: WarmAppDataOpts = {}): void {
  const configVersion = opts.configVersion;
  const authed = opts.userId != null;
  if (authed) {
    void fetchQueryCache("subscriptions:me", () =>
      apiFetch<SubscriptionsMe>("/subscriptions/me"),
    ).catch(() => undefined);
    void fetchQueryCache("rewards:balance", () => apiFetch<RewardsBalance>("/rewards")).catch(
      () => undefined,
    );
  }

  void (async () => {
    for (const months of [...PREMIUM_QUOTE_MONTHS, 1]) {
      await fetchQueryCache(premiumQuoteCacheKey(months, configVersion), () =>
        apiFetch<Quote>("/orders/quote", {
          method: "POST",
          body: JSON.stringify({
            asset: "PREMIUM",
            fiat_currency: "UZS",
            quantity: months,
          }),
        }),
      ).catch(() => undefined);
    }
  })();

  void fetchQueryCache("home:packages", () => apiFetch<PackagesPayload>("/packages"))
    .then(async (packagesPayload) => {
      if (!packagesPayload?.items?.length) return;
      const def = packagesPayload.items.find((p) => p.is_default) || packagesPayload.items[0];
      const qty = Number(def?.quantity) || 50;
      await fetchQueryCache(starsQuoteCacheKey(qty, configVersion), () =>
        apiFetch<Quote>("/orders/quote", {
          method: "POST",
          body: JSON.stringify({
            asset: "STARS",
            fiat_currency: "UZS",
            quantity: qty,
          }),
        }),
      );
    })
    .catch(() => undefined);
}

function scheduleAfterFirstPaint(task: () => void): void {
  if (typeof window === "undefined") {
    task();
    return;
  }
  const idle = window.requestIdleCallback;
  if (typeof idle === "function") {
    idle(() => task(), { timeout: 1800 });
    return;
  }
  window.setTimeout(task, 1500);
}

async function runInWaves(jobs: Array<() => Promise<unknown>>): Promise<void> {
  const size = 2;
  for (let index = 0; index < jobs.length; index += size) {
    await Promise.all(
      jobs.slice(index, index + size).map((job) => job().catch(() => undefined)),
    );
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
}

/**
 * After splash gate: kick home-critical + heavier catalogs. Never awaited by boot.
 */
export async function warmAppData(opts: WarmAppDataOpts = {}): Promise<void> {
  const locale = (opts.locale || "en").slice(0, 2);
  warmHomeFirst(opts);
  scheduleAfterFirstPaint(() => {
    warmHomeSoon(opts);
    warmAppDataBackground({ ...opts, locale, userId: opts.userId });
  });
}

/** Background warm after the first screen — safe to fail / take long. */
export function warmAppDataBackground(opts: WarmAppDataOpts = {}): void {
  const locale = (opts.locale || "en").slice(0, 2);
  const userKey = opts.userId != null ? opts.userId : null;
  const authed = userKey != null;

  const jobs: Array<() => Promise<unknown>> = [
    () =>
      authed
        ? fetchQueryCache("orders:list:all", async () => {
            const data = await apiFetch<OrdersPage>("/orders?page=1&page_size=20");
            return { items: data.items as Order[], total: data.total };
          })
        : Promise.resolve(),
    () =>
      fetchQueryCache("subscriptions:plans", () =>
        apiFetch<SubscriptionPlansResponse>("/subscriptions/plans"),
      ),
    () => fetchQueryCache("home:leaderboards", () => apiFetch<LeaderboardsPayload>("/leaderboards")),
    () =>
      fetchQueryCache(giftsListCacheKey(locale, userKey), async () => {
        const data = await apiFetch<{ items: TelegramGift[]; total: number }>(
          `/gifts?locale=${encodeURIComponent(locale)}&page=1&page_size=12`,
        );
        return {
          items: data.items ?? [],
          total: Number(data.total) || 0,
          page: 1,
        };
      }),
    () => warmNftsListIfEmpty(userKey),
    () =>
      fetchQueryCache(NFT_FACETS_CACHE_KEY, async () => {
        const payload = await apiFetch<NftFacetsPayload>("/nfts/facets");
        return mapNftFacetsPayload(payload);
      }),
    () =>
      authed
        ? fetchQueryCache(BALANCE_LEDGER_ALL_KEY, async () => {
            const res = await fetchRewardLedger({ page: 1, pageSize: 20 });
            return { items: res.items as RewardLedgerEntry[], total: res.total, page: 1 };
          })
        : Promise.resolve(),
  ];
  if (authed) {
    for (const tab of ["special", "referrals", "buys"] as const) {
      jobs.push(() =>
        fetchQueryCache(`tasks:section:${tab}`, async () => {
          const data = await apiFetch<TasksPage>(`/tasks?tab=${tab}&page=1&page_size=50`);
          return data.items ?? [];
        }),
      );
    }
  }
  if (inventoryWarmEnabled(opts)) {
    jobs.push(() =>
      fetchQueryCache(INVENTORY_OWNED_LIST_KEY, async () => {
        const data = await apiFetch<NftsPage>("/inventory?page=1&page_size=12&sort=mix");
        return { items: data.items ?? [], total: Number(data.total) || 0, page: 1 };
      }),
    );
    jobs.push(() =>
      fetchQueryCache(INVENTORY_FACETS_KEY, async () => {
        const payload = await apiFetch<NftFacetsPayload>("/inventory/facets");
        return mapNftFacetsPayload(payload);
      }),
    );
  }
  void runInWaves(jobs);
}

/** Idle/hover prefetch for a primary app route (API payloads, not just JS). */
export function warmRouteData(href: string, opts: WarmAppDataOpts = {}): void {
  const locale = (opts.locale || "en").slice(0, 2);
  const userKey = opts.userId != null ? opts.userId : null;
  const path = href.split("?")[0].replace(/\/$/, "") || "/";

  const run = (fn: () => Promise<unknown>) => {
    void fn().catch(() => undefined);
  };

  if (path === "/shop" || path === "/" || path.endsWith("/en") || /\/[a-z]{2}$/.test(path)) {
    run(() => warmShopAnnouncementsForLocale(locale));
    if (userKey != null) {
      run(() => fetchQueryCache("referral:summary", () => apiFetch("/referral")));
      run(() =>
        fetchQueryCache("spend-gifts:list", () =>
          apiFetch<SpendGiftsResponse>("/spend-gifts"),
        ),
      );
    }
    return;
  }
  if (path === "/rating") {
    run(() => fetchQueryCache("home:leaderboards", () => apiFetch("/leaderboards")));
    return;
  }
  if (path.includes("/gifts") && !path.includes("/gifts/")) {
    run(() =>
      fetchQueryCache(giftsListCacheKey(locale, userKey), async () => {
        const data = await apiFetch<{ items: TelegramGift[]; total: number }>(
          `/gifts?locale=${encodeURIComponent(locale)}&page=1&page_size=12`,
        );
        return { items: data.items ?? [], total: Number(data.total) || 0, page: 1 };
      }),
    );
    return;
  }
  if (path.includes("/nfts") && !/\/nfts\/[^/]+/.test(path)) {
    run(() => warmNftsListIfEmpty(userKey));
    run(() =>
      fetchQueryCache(NFT_FACETS_CACHE_KEY, async () => {
        const payload = await apiFetch<NftFacetsPayload>("/nfts/facets");
        return mapNftFacetsPayload(payload);
      }),
    );
    return;
  }
  if (path.includes("/orders")) {
    if (userKey == null) return;
    run(() =>
      fetchQueryCache("orders:list:all", async () => {
        const data = await apiFetch<OrdersPage>("/orders?page=1&page_size=20");
        return { items: data.items as Order[], total: data.total };
      }),
    );
    return;
  }
  if (path.includes("/tasks")) {
    if (userKey == null) return;
    for (const tab of ["special", "referrals", "buys"] as const) {
      run(() =>
        fetchQueryCache(`tasks:section:${tab}`, async () => {
          const data = await apiFetch<TasksPage>(`/tasks?tab=${tab}&page=1&page_size=50`);
          return data.items ?? [];
        }),
      );
    }
    return;
  }
  if (path.includes("/referral")) {
    if (userKey == null) return;
    run(() => fetchQueryCache("referral:summary", () => apiFetch("/referral")));
    return;
  }
  if (path.includes("/balance")) {
    if (userKey == null) return;
    run(() => fetchQueryCache("rewards:balance", () => apiFetch<RewardsBalance>("/rewards")));
    run(() =>
      fetchQueryCache(BALANCE_LEDGER_ALL_KEY, async () => {
        const res = await fetchRewardLedger({ page: 1, pageSize: 20 });
        return { items: res.items, total: res.total, page: 1 };
      }),
    );
    run(() =>
      fetchQueryCache(balanceTopupQuoteCacheKey(50, opts.configVersion), () =>
        fetchBalanceTopupQuote(50),
      ),
    );
    return;
  }
  if (
    path.includes("/inventory") &&
    !/\/inventory\/[^/]+/.test(path) &&
    inventoryWarmEnabled({ ...opts, userId: userKey })
  ) {
    run(() =>
      fetchQueryCache(INVENTORY_OWNED_LIST_KEY, async () => {
        const data = await apiFetch<NftsPage>("/inventory?page=1&page_size=12&sort=mix");
        return { items: data.items ?? [], total: Number(data.total) || 0, page: 1 };
      }),
    );
    run(() =>
      fetchQueryCache(INVENTORY_FACETS_KEY, async () => {
        const payload = await apiFetch<NftFacetsPayload>("/inventory/facets");
        return mapNftFacetsPayload(payload);
      }),
    );
    run(() =>
      fetchQueryCache("inventory:history", async () => {
        const data = await apiFetch<{ items: unknown[]; total: number }>(
          "/inventory/history?page=1&page_size=20",
        );
        return { items: data.items ?? [], total: Number(data.total) || 0, page: 1 };
      }),
    );
    return;
  }
  if (path.includes("/subscriptions")) {
    run(() => fetchQueryCache("subscriptions:me", () => apiFetch("/subscriptions/me")));
    run(() =>
      fetchQueryCache("subscriptions:plans", () => apiFetch("/subscriptions/plans")),
    );
  }
}

/** Seed gift/NFT detail cache from a list row for instant navigation. */
export function seedGiftDetailCache(
  gift: TelegramGift,
  opts: { locale: string; userId?: number | null },
): void {
  const priceUserKey = opts.userId != null ? String(opts.userId) : "anon";
  const key = `gifts:detail:${gift.gift_id}:${priceUserKey}`;
  writeQueryCache(key, gift);
  void fetchQueryCache(key, () =>
    apiFetch<TelegramGift>(
      `/gifts/${encodeURIComponent(gift.gift_id)}?locale=${encodeURIComponent(opts.locale)}`,
    ),
  ).catch(() => undefined);
}

export function seedNftDetailCache(
  nft: NftListing,
  opts: { userId?: number | null },
): void {
  const id = (nft.slug || nft.id || nft.address || "").trim();
  if (!id) return;
  const priceUserKey = opts.userId != null ? String(opts.userId) : "anon";
  const key = `nfts:detail:${id}:${priceUserKey}`;
  writeQueryCache(key, nft);
  void fetchQueryCache(key, () =>
    apiFetch<NftListing>(`/nfts/${encodeURIComponent(id)}`),
  ).catch(() => undefined);
}

export function seedInventoryDetailCache(
  nft: NftListing,
  opts: { userId?: number | null },
): void {
  const id = (nft.slug || nft.id || nft.address || "").trim();
  if (!id) return;
  const priceUserKey = opts.userId != null ? String(opts.userId) : "anon";
  const key = `inventory:detail:${id}:${priceUserKey}`;
  writeQueryCache(key, nft);
  void fetchQueryCache(key, () =>
    apiFetch<NftListing>(`/inventory/${encodeURIComponent(id)}`),
  ).catch(() => undefined);
}
