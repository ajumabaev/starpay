"use client";

import { Package } from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { OrderListItem } from "@/components/orders/order-list-item";
import { OrderListItemSkeleton, OrdersListSkeleton } from "@/components/ui/skeleton";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { ORDERS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { useOrdersInfiniteQuery } from "@/lib/hooks/use-orders-infinite-query";
import { dictionaries } from "@/lib/i18n";

type OrdersTab = "all" | "completed" | "cancelled";

const TABS: { id: OrdersTab; statuses: string; labelKey: string; emptyKey: string }[] = [
  {
    id: "all",
    statuses: "",
    labelKey: "ordersTabAll",
    emptyKey: "emptyOrdersAll",
  },
  {
    id: "completed",
    statuses: "completed",
    labelKey: "ordersTabCompleted",
    emptyKey: "emptyOrdersCompleted",
  },
  {
    id: "cancelled",
    statuses: "cancelled,failed",
    labelKey: "ordersTabCancelled",
    emptyKey: "emptyOrdersCancelled",
  },
];

export default function OrdersPage() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const [tab, setTab] = useState<OrdersTab>("all");

  const activeTab = useMemo(() => TABS.find((row) => row.id === tab) || TABS[0], [tab]);

  const {
    items,
    loading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    reload,
  } = useOrdersInfiniteQuery(activeTab.statuses);

  useDomainEventReload(ORDERS_DOMAIN_EVENTS, reload, {
    scope: "orders",
    debounceMs: 300,
    invalidatePrefix: "orders:",
  });

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  const emptyCopy = t[activeTab.emptyKey] || t.emptyOrders;

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3">
      <div
        className="flex gap-1 rounded-full bg-surface p-1"
        role="tablist"
        aria-label={t.navOrders}
      >
        {TABS.map((row) => {
          const active = tab === row.id;
          return (
            <button
              key={row.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(row.id)}
              className={cn(
                "flex-1 rounded-full px-2 py-2 text-center text-xs font-semibold transition sm:text-sm h-[50px]",
                active
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {t[row.labelKey]}
            </button>
          );
        })}
      </div>

      {loading && items.length === 0 ? (
        <OrdersListSkeleton count={3} />
      ) : items.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-16">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <Package size={34} weight="fill" />
          </span>
          <p className="text-center text-sm text-muted-foreground">{emptyCopy}</p>
        </div>
      ) : (
        <div className="relative flex flex-col gap-2">
          {items.map((order) => (
            <OrderListItem
              key={order.id}
              order={order}
              locale={locale}
              timeZone={user?.timezone}
              onChanged={reload}
            />
          ))}
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
          {loadingMore ? <OrderListItemSkeleton /> : null}
        </div>
      )}
    </PageContainer>
  );
}
