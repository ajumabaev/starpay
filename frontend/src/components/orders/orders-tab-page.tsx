"use client";

import { Package } from "@phosphor-icons/react";
import { useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { OrderListItem } from "@/components/orders/order-list-item";
import { UnderlineTabNav } from "@/components/ui/underline-tab-nav";
import { InfiniteScrollAnchor } from "@/components/ui/infinite-scroll-anchor";
import { OrderListItemSkeleton, OrdersListSkeleton } from "@/components/ui/skeleton";
import { showApiErrorToast } from "@/lib/api-errors";
import { ORDERS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { useOrdersInfiniteQuery } from "@/lib/hooks/use-orders-infinite-query";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { dictionaries } from "@/lib/i18n";

export type OrdersListTab = "all" | "completed" | "cancelled";

const TABS: {
  id: OrdersListTab;
  href: string;
  statuses: string;
  labelKey: "ordersTabAll" | "ordersTabCompleted" | "ordersTabCancelled";
  emptyKey: "emptyOrdersAll" | "emptyOrdersCompleted" | "emptyOrdersCancelled";
}[] = [
  {
    id: "all",
    href: "/orders/all",
    statuses: "",
    labelKey: "ordersTabAll",
    emptyKey: "emptyOrdersAll",
  },
  {
    id: "completed",
    href: "/orders/completed",
    statuses: "completed",
    labelKey: "ordersTabCompleted",
    emptyKey: "emptyOrdersCompleted",
  },
  {
    id: "cancelled",
    href: "/orders/cancelled",
    statuses: "cancelled,failed",
    labelKey: "ordersTabCancelled",
    emptyKey: "emptyOrdersCancelled",
  },
];

export function OrdersTabPage({ tab }: { tab: OrdersListTab }) {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const active = TABS.find((row) => row.id === tab) || TABS[0];
  const [expandedOrderId, setExpandedOrderId] = useState<string | null>(null);

  const {
    items,
    loading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    reload,
  } = useOrdersInfiniteQuery(active.statuses);

  useDomainEventReload(ORDERS_DOMAIN_EVENTS, reload, {
    scope: "orders",
    debounceMs: 300,
    invalidatePrefix: "orders:",
  });

  useEffect(() => {
    if (error) showApiErrorToast(error, locale);
  }, [error, locale]);

  // Switching tabs should collapse any open gift/nft panel.
  useEffect(() => {
    setExpandedOrderId(null);
  }, [tab]);

  const emptyCopy = t[active.emptyKey] || t.emptyOrders;
  usePageOnboardingReady(active.href, !loading, {
    emptyList: !loading && items.length === 0,
  });

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col gap-3 !pt-0">
      <div data-onboard="orders-tabs">
        <UnderlineTabNav
          ariaLabel={t.navOrders}
          activeId={tab}
          items={TABS.map((row) => ({
            id: row.id,
            href: row.href,
            label: t[row.labelKey],
          }))}
        />
      </div>

      {loading && items.length === 0 ? (
        <OrdersListSkeleton count={10} />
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
        <div className="relative grid grid-cols-1 gap-2 lg:grid-cols-2">
          {items.map((order, index) => (
            <div key={order.id} className="min-w-0" data-onboard={index === 0 ? "orders-card" : undefined}>
              <OrderListItem
                order={order}
                locale={locale}
                timeZone={user?.timezone}
                onChanged={reload}
                detailsExpanded={expandedOrderId === order.id}
                onDetailsExpandedChange={(open) => {
                  setExpandedOrderId(open ? order.id : null);
                }}
              />
            </div>
          ))}
          <InfiniteScrollAnchor ref={sentinelRef} active={hasMore} />
          {loadingMore ? <OrderListItemSkeleton /> : null}
        </div>
      )}
    </PageContainer>
  );
}
