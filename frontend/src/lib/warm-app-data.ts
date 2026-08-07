import { apiFetch } from "@/lib/api";
import type { Asset, Order, OrdersPage, StarsPackage } from "@/lib/orders";
import { writeQueryCache } from "@/lib/query-cache";
import type { RewardsBalance } from "@/lib/rewards";
import type { SubscriptionsMe } from "@/lib/subscriptions";
import type { TasksPage } from "@/lib/tasks";

type AssetsPayload = { items: Asset[] };
type PackagesPayload = { items: StarsPackage[] };

/**
 * Prefetch critical API payloads into the client query cache during splash,
 * so the first SPA screens paint without skeleton when possible.
 * Failures are ignored — pages fall back to their own skeleton loaders.
 */
export async function warmAppData(): Promise<void> {
  const tasks: Promise<unknown>[] = [
    apiFetch<AssetsPayload>("/assets")
      .then((data) => {
        writeQueryCache("home:assets", data);
      })
      .catch(() => undefined),
    apiFetch<PackagesPayload>("/packages")
      .then((data) => {
        writeQueryCache("home:packages", data);
      })
      .catch(() => undefined),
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
  ];

  await Promise.all(tasks);
}
