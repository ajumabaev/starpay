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
import { SUBSCRIPTIONS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { getFiatShortLabel } from "@/lib/currency-labels";
import { formatFiat } from "@/lib/format";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries } from "@/lib/i18n";
import { copyWithFeedback } from "@/lib/copy";
import {
  isSubscriptionAwaitingPayment,
  isSubscriptionScopedEvent,
  type SubscriptionOrder,
} from "@/lib/subscriptions";

export function SubscriptionPayPage() {
  const params = useParams<{ id: string }>();
  const orderId = params?.id;
  const { locale } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];

  const fetcher = useCallback(() => {
    if (!orderId) return Promise.reject(new Error("missing id"));
    return apiFetch<SubscriptionOrder>(`/subscriptions/orders/${orderId}`);
  }, [orderId]);

  const { data: order, loading, error, reload } = useCachedQuery<SubscriptionOrder>(
    orderId ? `subscriptions:order:${orderId}` : null,
    fetcher,
    { staleMs: 30_000 },
  );

  useDomainEventReload(SUBSCRIPTIONS_DOMAIN_EVENTS, reload, {
    scope: "subscriptions",
    debounceMs: 180,
    invalidatePrefix: orderId ? `subscriptions:order:${orderId}` : "subscriptions:",
    shouldHandle: (_event, data) => isSubscriptionScopedEvent(orderId, data),
  });

  useEffect(() => {
    if (!orderId || isNotFoundError(error)) return;
    if (error && !order) showApiErrorToast(error, locale);
  }, [error, locale, order, orderId, router]);

  useEffect(() => {
    if (!order || !orderId) return;
    if (!isSubscriptionAwaitingPayment(order)) {
      router.replace("/profile");
    }
  }, [order, orderId, router]);

  useEffect(() => {
    if (!orderId || isNotFoundError(error)) return;
    if (order && !isSubscriptionAwaitingPayment(order)) return;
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

  const awaiting = isSubscriptionAwaitingPayment(order);
  const payment = order?.payment;
  const amountToPay = payment?.amount_to_pay || order?.amount_fiat || "";
  const currency = payment?.fiat_currency || order?.fiat_currency || "UZS";
  const card = payment?.card;

  const copyAmount = () => {
    copyWithFeedback(String(amountToPay).replace(/[\s,]/g, ""), t.amountCopied, t.actionFailed);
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
