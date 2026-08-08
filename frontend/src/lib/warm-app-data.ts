import { apiFetch } from "@/lib/api";
import type { TelegramGift } from "@/lib/gifts";
import type { Asset, Order, OrdersPage, Quote, StarsPackage } from "@/lib/orders";
import { writeQueryCache } from "@/lib/query-cache";
import {
  giftsListCacheKey,
  PREMIUM_QUOTE_MONTHS,
  premiumQuoteCacheKey,
  starsQuoteCacheKey,
} from "@/lib/quote-cache";
import type { RewardsBalance } from "@/lib/rewards";
import type { SubscriptionPlansResponse, SubscriptionsMe } from "@/lib/subscriptions";
import type { TasksPage } from "@/lib/tasks";

type AssetsPayload = { items: Asset[] };
type PackagesPayload = { items: StarsPackage[] };

export type WarmAppDataOpts = {
  locale?: string;
  userId?: number | null;
};

/**
 * Prefetch critical API payloads into the client query cache during splash,
 * so the first SPA screens paint without skeleton when possible.
 * Failures are ignored — pages fall back to their own skeleton loaders.
 */
export async function warmAppData(opts: WarmAppDataOpts = {}): Promise<void> {
  const locale = (opts.locale || "en").slice(0, 2);
  const userKey = opts.userId != null ? opts.userId : null;

  const packagesPromise = apiFetch<PackagesPayload>("/packages")
    .then((data) => {
      writeQueryCache("home:packages", data);
      return data;
    })
    .catch(() => undefined);

  const tasks: Promise<unknown>[] = [
    apiFetch<AssetsPayload>("/assets")
      .then((data) => {
        writeQueryCache("home:assets", data);
      })
      .catch(() => undefined),
    packagesPromise,
    apiFetch<OrdersPage>("/orders?page=1&page_size=20")
      .then((data) => {
        writeQueryCache("orders:list:all", {
          items: data.items as Order[],
          total: data.total,
        });
      })
      .catch(() => undefined),
    apiFetch<SubscriptionsMe>("/subscriptions/me")
      .then((data) => {
        writeQueryCache("subscriptions:me", data);
      })
      .catch(() => undefined),
    apiFetch<SubscriptionPlansResponse>("/subscriptions/plans")
      .then((data) => {
        writeQueryCache("subscriptions:plans", data);
      })
      .catch(() => undefined),
    apiFetch<RewardsBalance>("/rewards")
      .then((data) => {
        writeQueryCache("rewards:balance", data);
      })
      .catch(() => undefined),
    apiFetch<TasksPage>("/tasks?tab=special&page=1&page_size=20")
      .then((data) => {
        writeQueryCache("tasks:special", data);
      })
      .catch(() => undefined),
    apiFetch<{ items: TelegramGift[]; total: number }>(
      `/gifts?locale=${encodeURIComponent(locale)}&page=1&page_size=12`,
    )
      .then((data) => {
        writeQueryCache(giftsListCacheKey(locale, userKey), {
          items: data.items ?? [],
          total: Number(data.total) || 0,
          page: 1,
        });
      })
      .catch(() => undefined),
    // Premium quotes — all package rows need a price.
    ...PREMIUM_QUOTE_MONTHS.map((months) =>
      apiFetch<Quote>("/orders/quote", {
        method: "POST",
        body: JSON.stringify({
          asset: "PREMIUM",
          fiat_currency: "UZS",
          quantity: months,
        }),
      })
        .then((quote) => {
          writeQueryCache(premiumQuoteCacheKey(months), quote);
        })
        .catch(() => undefined),
    ),
  ];

  // Stars default-package quote after packages resolve (needs default qty).
  tasks.push(
    packagesPromise.then(async (packagesPayload) => {
      if (!packagesPayload?.items?.length) return;
      const def =
        packagesPayload.items.find((p) => p.is_default) || packagesPayload.items[0];
      const qty = Number(def?.quantity) || 50;
      try {
        const quote = await apiFetch<Quote>("/orders/quote", {
          method: "POST",
          body: JSON.stringify({
            asset: "STARS",
            fiat_currency: "UZS",
            quantity: qty,
          }),
        });
        writeQueryCache(starsQuoteCacheKey(qty), quote);
      } catch {
        /* ignore */
      }
    }),
  );

  await Promise.all(tasks);
}
