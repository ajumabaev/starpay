"use client";

import { Check } from "@phosphor-icons/react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { NotFoundView } from "@/components/not-found-view";
import { PageContainer } from "@/components/layout/page-section";
import { SuccessPageSkeleton } from "@/components/ui/skeleton";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { formatDateTimeNoSeconds } from "@/lib/datetime";
import { isOrderScopedEvent, ORDERS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { formatCrypto, shortUsername } from "@/lib/format";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";
import { isOrderAwaitingPayment, orderQuantity, type Order } from "@/lib/orders";
import { openPremiumManualSupport } from "@/lib/premium-manual-support";
import { copyWithFeedback } from "@/lib/copy";

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-4">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">{label}</span>
      <span className="min-w-0 break-all text-right text-xs font-semibold text-foreground">{value}</span>
    </div>
  );
}

export default function OrderSuccessPage() {
  const params = useParams<{ id: string }>();
  const orderId = params?.id;
  const { locale, user, publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];

  const fetcher = useCallback(() => {
    if (!orderId) return Promise.reject(new Error("missing id"));
    return apiFetch<Order>(`/orders/${orderId}`);
  }, [orderId]);

  const { data: order, loading, error, reload } = useCachedQuery<Order>(
    orderId ? `orders:detail:${orderId}` : null,
    fetcher,
    { staleMs: 10_000 },
  );

  useDomainEventReload(ORDERS_DOMAIN_EVENTS, reload, {
    scope: "orders",
    debounceMs: 180,
    invalidatePrefix: orderId ? `orders:detail:${orderId}` : "orders:",
    shouldHandle: (_event, data) => isOrderScopedEvent(orderId, data),
  });

  useEffect(() => {
    if (!orderId || isNotFoundError(error)) return;
    if (error && !order) showApiErrorToast(error, locale);
  }, [error, locale, order, orderId, router]);

  // After payment / cancel / fail this screen is closed — go to orders list.
  // Status toasts come from EventStreamProvider (SSE) — don't toast here.
  useEffect(() => {
    if (!order || !orderId) return;
    if (!isOrderAwaitingPayment(order)) {
      if (!publicConfig) return;
      const opened = openPremiumManualSupport({
        order,
        supportUrl: publicConfig.support_url,
        textTemplate: t.premiumManualSupportText,
      });
      if (opened === "leave") return;
      router.replace("/orders/all");
    }
  }, [order, orderId, publicConfig, router, t.premiumManualSupportText]);

  const awaiting = isOrderAwaitingPayment(order);
  // Order book total only — fee / unique digits are on the pay page.
  const totalAmount = order?.amount_fiat;
  const totalDisplay =
    totalAmount != null && String(totalAmount).length > 0
      ? formatUzsAsDisplay(totalAmount, currencyId, publicConfig, locale)
      : "-";
  const recipientFull = String(order?.recipient || order?.destination_address || "").replace(
    /^@/,
    "",
  );

  const copy = (value: string) => {
    copyWithFeedback(value, t.copied, t.actionFailed);
  };

  if (!orderId || isNotFoundError(error)) return <NotFoundView />;

  return (
    <PageContainer maxWidth="buy-form" className="flex-1 flex justify-center flex-col gap-[var(--space-section)]">
      {loading && !order ? (
        <SuccessPageSkeleton />
      ) : !order || !awaiting ? null : (
        <div className="flex flex-col gap-6 pb-4">
          <div className="flex flex-col items-center gap-3">
            <span
              className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
              style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
              aria-hidden
            >
              <Check size={34} weight="bold" />
            </span>
            <h1 className="text-xl font-bold tracking-tight text-foreground">{t.orderSuccessTitle}</h1>
          </div>

          <div className="rounded-[12px] bg-surface px-3 divide-y divide-border-subtle">
            <DetailRow
              label={t.orderId}
              value={
                <button
                  type="button"
                  className="text-right font-mono text-xs text-primary hover:underline"
                  onClick={() => copy(String(order.number))}
                  aria-label={t.orderId}
                >
                  {order.number}
                </button>
              }
            />
            <DetailRow
              label={t.createdAt}
              value={formatDateTimeNoSeconds(order.created_at, locale, user?.timezone)}
            />
            <DetailRow
              label={t.recipient}
              value={
                <button
                  type="button"
                  className="text-right text-xs text-primary hover:underline"
                  onClick={() => copy(recipientFull)}
                  aria-label={t.recipient}
                  title={recipientFull}
                >
                  {shortUsername(recipientFull)}
                </button>
              }
            />
            <DetailRow
              label={
                order.asset?.toUpperCase() === "PREMIUM" || order.product_type === "premium"
                  ? t.period
                  : t.quantity
              }
              value={
                order.asset?.toUpperCase() === "GIFTS" || order.product_type === "gifts"
                  ? t.giftQuantityOne
                  : order.asset?.toUpperCase() === "NFT" || order.product_type === "nft"
                    ? t.nftQuantityOne
                    : order.asset?.toUpperCase() === "PREMIUM" || order.product_type === "premium"
                      ? premiumPeriodLabel(t, Number(orderQuantity(order)))
                      : (
                          <StarsCryptoAmount
                            amount={orderQuantity(order)}
                            className="text-xs font-semibold text-foreground"
                          />
                        )
              }
            />
            <DetailRow label={t.total} value={totalDisplay} />
          </div>
        </div>
      )}
    </PageContainer>
  );
}
