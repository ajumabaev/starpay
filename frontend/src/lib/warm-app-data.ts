import { apiFetch } from "@/lib/api";
import type { Asset, Order, OrdersPage, StarsPackage } from "@/lib/orders";
import { writeQueryCache } from "@/lib/query-cache";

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
  ];

  await Promise.all(tasks);
}
