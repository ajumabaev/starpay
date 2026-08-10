import { apiFetch } from "@/lib/api";
import type { TelegramGift } from "@/lib/gifts";
import type { NftFacetsPayload, NftListing, NftsPage } from "@/lib/nfts";
import { NFT_FACETS_CACHE_KEY, mapNftFacetsPayload } from "@/lib/nfts";
import type { Asset, Order, OrdersPage, Quote, StarsPackage } from "@/lib/orders";
import { fetchQueryCache, peekQueryCache, writeQueryCache } from "@/lib/query-cache";
import {
  giftsListCacheKey,
  PREMIUM_QUOTE_MONTHS,
  premiumQuoteCacheKey,
  starsQuoteCacheKey,
} from "@/lib/quote-cache";
import type { ReferralSummary, RewardsBalance } from "@/lib/rewards";
import type { SubscriptionPlansResponse, SubscriptionsMe } from "@/lib/subscriptions";
import type { TasksPage } from "@/lib/tasks";

type AssetsPayload = { items: Asset[] };
type PackagesPayload = { items: StarsPackage[] };
type LeaderboardsPayload = {
  daily: unknown[];
  weekly: unknown[];
  monthly: unknown[];
};

export type WarmAppDataOpts = {
  locale?: string;
  userId?: number | null;
};

/** Splash must not wait forever — home paints; heavy catalogs continue in background. */
const SPLASH_WARM_BUDGET_MS = 2500;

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

function withBudget<T>(promise: Promise<T>, ms: number): Promise<T | undefined> {
  return new Promise((resolve) => {
    let settled = false;
    const timer = globalThis.setTimeout(() => {
      if (settled) return;
      settled = true;
      resolve(undefined);
    }, ms);
    promise
      .then((value) => {
        if (settled) return;
        settled = true;
        globalThis.clearTimeout(timer);
        resolve(value);
      })
      .catch(() => {
        if (settled) return;
        settled = true;
        globalThis.clearTimeout(timer);
        resolve(undefined);
      });
  });
}

/**
 * Critical warm for splash: home buy flow only.
 * Gifts/NFTs/Telethon catalogs are deferred — they can take seconds–minutes.
 */
export async function warmAppData(opts: WarmAppDataOpts = {}): Promise<void> {
  const locale = (opts.locale || "en").slice(0, 2);

  const packagesPromise = fetchQueryCache("home:packages", () =>
    apiFetch<PackagesPayload>("/packages"),
  ).catch(() => undefined);

  const critical: Promise<unknown>[] = [
    fetchQueryCache("home:assets", () => apiFetch<AssetsPayload>("/assets")).catch(() => undefined),
    packagesPromise,
    fetchQueryCache("subscriptions:me", () => apiFetch<SubscriptionsMe>("/subscriptions/me")).catch(
      () => undefined,
    ),
    fetchQueryCache("rewards:balance", () => apiFetch<RewardsBalance>("/rewards")).catch(
      () => undefined,
    ),
    ...PREMIUM_QUOTE_MONTHS.map((months) =>
      fetchQueryCache(premiumQuoteCacheKey(months), () =>
        apiFetch<Quote>("/orders/quote", {
          method: "POST",
          body: JSON.stringify({
            asset: "PREMIUM",
            fiat_currency: "UZS",
            quantity: months,
          }),
        }),
      ).catch(() => undefined),
    ),
    packagesPromise.then(async (packagesPayload) => {
      if (!packagesPayload?.items?.length) return;
      const def =
        packagesPayload.items.find((p) => p.is_default) || packagesPayload.items[0];
      const qty = Number(def?.quantity) || 50;
      try {
        await fetchQueryCache(starsQuoteCacheKey(qty), () =>
          apiFetch<Quote>("/orders/quote", {
            method: "POST",
            body: JSON.stringify({
              asset: "STARS",
              fiat_currency: "UZS",
              quantity: qty,
            }),
          }),
        );
      } catch {
        /* ignore */
      }
    }),
  ];

  await withBudget(Promise.all(critical), SPLASH_WARM_BUDGET_MS);

  // Heavy / non-blocking: catalogs + lists that may hit Telethon.
  void warmAppDataBackground({ locale, userId: opts.userId });
}

/** Background warm after splash — safe to fail / take long. */
export function warmAppDataBackground(opts: WarmAppDataOpts = {}): void {
  const locale = (opts.locale || "en").slice(0, 2);
  const userKey = opts.userId != null ? opts.userId : null;

  void Promise.all([
    fetchQueryCache("orders:list:all", async () => {
      const data = await apiFetch<OrdersPage>("/orders?page=1&page_size=20");
      return { items: data.items as Order[], total: data.total };
    }).catch(() => undefined),
    fetchQueryCache("subscriptions:plans", () =>
      apiFetch<SubscriptionPlansResponse>("/subscriptions/plans"),
    ).catch(() => undefined),
    fetchQueryCache("tasks:list:special", async () => {
      const data = await apiFetch<TasksPage>("/tasks?tab=special&page=1&page_size=5");
      return { items: data.items ?? [], total: Number(data.total) || 0, page: 1 };
    }).catch(() => undefined),
    fetchQueryCache(giftsListCacheKey(locale, userKey), async () => {
      const data = await apiFetch<{ items: TelegramGift[]; total: number }>(
        `/gifts?locale=${encodeURIComponent(locale)}&page=1&page_size=12`,
      );
      return {
        items: data.items ?? [],
        total: Number(data.total) || 0,
        page: 1,
      };
    }).catch(() => undefined),
    warmNftsListIfEmpty(userKey).catch(() => undefined),
    fetchQueryCache(NFT_FACETS_CACHE_KEY, async () => {
      const payload = await apiFetch<NftFacetsPayload>("/nfts/facets");
      return mapNftFacetsPayload(payload);
    }).catch(() => undefined),
    fetchQueryCache("referral:summary", () => apiFetch<ReferralSummary>("/referral")).catch(
      () => undefined,
    ),
    fetchQueryCache("home:leaderboards", () =>
      apiFetch<LeaderboardsPayload>("/leaderboards"),
    ).catch(() => undefined),
  ]);
}

/** Idle/hover prefetch for a primary app route (API payloads, not just JS). */
export function warmRouteData(href: string, opts: WarmAppDataOpts = {}): void {
  const locale = (opts.locale || "en").slice(0, 2);
  const userKey = opts.userId != null ? opts.userId : null;
  const path = href.split("?")[0].replace(/\/$/, "") || "/";

  const run = (fn: () => Promise<unknown>) => {
    void fn().catch(() => undefined);
  };

  if (path === "/" || path.endsWith("/en") || /\/[a-z]{2}$/.test(path)) {
    run(() => fetchQueryCache("referral:summary", () => apiFetch("/referral")));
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
    run(() =>
      fetchQueryCache("orders:list:all", async () => {
        const data = await apiFetch<OrdersPage>("/orders?page=1&page_size=20");
        return { items: data.items as Order[], total: data.total };
      }),
    );
    return;
  }
  if (path.includes("/tasks")) {
    run(() =>
      fetchQueryCache("tasks:list:special", async () => {
        const data = await apiFetch<TasksPage>("/tasks?tab=special&page=1&page_size=5");
        return { items: data.items ?? [], total: Number(data.total) || 0, page: 1 };
      }),
    );
    return;
  }
  if (path.includes("/referral")) {
    run(() => fetchQueryCache("referral:summary", () => apiFetch("/referral")));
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
