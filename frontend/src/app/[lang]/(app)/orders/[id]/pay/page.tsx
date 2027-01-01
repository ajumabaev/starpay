"use client";

import { Copy } from "@phosphor-icons/react";
import { useParams } from "next/navigation";
import { useCallback, useEffect } from "react";

import { useAuth } from "@/components/auth-provider";
import { NotFoundView } from "@/components/not-found-view";
import { PageContainer } from "@/components/layout/page-section";
import { PayCheckoutLayout } from "@/components/orders/pay-checkout-layout";
import { PaymentCard } from "@/components/orders/payment-card";
import { PayPageSkeleton } from "@/components/ui/skeleton";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { isOrderScopedEvent, ORDERS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { getFiatShortLabel } from "@/lib/currency-labels";
import { formatFiat } from "@/lib/format";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries } from "@/lib/i18n";
import { stripGrouping } from "@/lib/numbers";
import { isOrderAwaitingPayment, type Order } from "@/lib/orders";
import { openPremiumManualSupport } from "@/lib/premium-manual-support";
import { copyWithFeedback } from "@/lib/copy";

export default function OrderPayPage() {
  const params = useParams<{ id: string }>();
  const orderId = params?.id;
  const { locale, publicConfig } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];

  const fetcher = useCallback(() => {
    if (!orderId) return Promise.reject(new Error("missing id"));
    return apiFetch<Order>(`/orders/${orderId}`);
  }, [orderId]);

  const { data: order, loading, error, reload } = useCachedQuery<Order>(
    orderId ? `orders:detail:${orderId}` : null,
    fetcher,
    { staleMs: 30_000 },
  );

  // Live path: SSE order.status_changed (+ soft resync on sse.connected).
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

  // Paid / cancelled / failed — pay page is gone; land on orders list.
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

  // Safety net while waiting for payment: refetch when the tab wakes
  // (SSE may have been dead and Redis pub/sub does not buffer).
  useEffect(() => {
    if (!orderId || isNotFoundError(error)) return;
    if (order && !isOrderAwaitingPayment(order)) return;
    const onVisible = () => {
      if (document.visibilityState === "visible") void reload();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", onVisible);
    };
  }, [error, order, orderId, reload]);

  const awaiting = isOrderAwaitingPayment(order);
  const payment = order?.payment;
  const amountToPay = payment?.amount_to_pay || order?.amount_fiat || "";
  const currency = payment?.fiat_currency || order?.fiat_currency || "UZS";
  const card = payment?.card;

  const copyAmount = () => {
    copyWithFeedback(stripGrouping(String(amountToPay)), t.amountCopied, t.actionFailed);
  };

  if (!orderId || isNotFoundError(error)) return <NotFoundView />;

  return (
    <PageContainer className="flex justify-center flex-col gap-[var(--space-section)]">
      {loading && !order ? (
        <PayPageSkeleton />
      ) : !order || !awaiting ? null : (
        <PayCheckoutLayout
          amount={
            <>
              <p className="text-xs font-medium text-muted-foreground">
                <span className="lg:hidden">{t.amount}</span>
                <span className="hidden lg:inline">{t.amountDue}</span>
              </p>
              <button
                type="button"
                onClick={copyAmount}
                aria-label={t.payCopyAmount}
                className={cn(
                  "inline-flex items-center gap-2.5 text-left",
                  "rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                )}
              >
                <Copy size={24} weight="bold" className="shrink-0 text-primary" aria-hidden />
                <span className="text-4xl font-bold tracking-tight text-foreground">
                  {formatFiat(amountToPay, currency)}{" "}
                  <span className="text-xl font-semibold text-muted-foreground">
                    {getFiatShortLabel(locale, currency)}
                  </span>
                </span>
              </button>
            </>
          }
          card={
            card ? (
              <PaymentCard
                number={card.number}
                holderName={card.holder_name}
                last4={card.last4}
              />
            ) : null
          }
          warning={
            <div className="rounded-[14px] bg-destructive/10 px-3 py-5">
              <p className="text-center text-sm font-semibold text-destructive lg:text-left">{t.payWarning}</p>
              <p className="mt-1.5 text-center text-xs text-muted-foreground lg:text-left">{t.payExactHint}</p>
            </div>
          }
        />
      )}
    </PageContainer>
  );
}
