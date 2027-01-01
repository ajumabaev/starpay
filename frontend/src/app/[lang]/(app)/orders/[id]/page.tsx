"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import { NotFoundView } from "@/components/not-found-view";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { isOrderAwaitingPayment, type Order } from "@/lib/orders";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";

/** Order detail UI removed — success + pay sheet when awaiting, otherwise orders list. */
export default function OrderDetailRedirectPage() {
  const params = useParams<{ id: string }>();
  const orderId = params?.id;
  const router = useLocalizedRouter();
  const { locale, publicConfig } = useAuth();
  const paymentMethods = resolvePaymentMethods(publicConfig);
  const startedRef = useRef(false);

  const fetcher = useCallback(() => {
    if (!orderId) return Promise.reject(new Error("missing id"));
    return apiFetch<Order>(`/orders/${orderId}`);
  }, [orderId]);

  const { data: order, error } = useCachedQuery<Order>(
    orderId ? `orders:detail:${orderId}` : null,
    fetcher,
    { staleMs: 5_000 },
  );

  useEffect(() => {
    if (!orderId || isNotFoundError(error)) return;
    if (error) {
      router.replace("/shop");
      return;
    }
    if (!order) return;
    if (isOrderAwaitingPayment(order)) {
      if (!startedRef.current) {
        startedRef.current = true;
        // Sheet shows book amount; charge with fee/unique digits is on /pay after checkout.
        const amount = order.amount_fiat || "";
        const currency = order.fiat_currency || "UZS";
        void startPayFlow(
          {
            kind: "order",
            id: orderId,
            amount: String(amount),
            currency: String(currency),
            payPath: `/orders/${orderId}/pay`,
          },
          paymentMethods,
          (path) => router.push(path),
        ).catch((err) => showApiErrorToast(err, locale));
      }
      router.replace(`/orders/${orderId}/success`);
      return;
    }
    router.replace("/orders/all");
  }, [error, locale, order, orderId, paymentMethods, router]);

  if (!orderId || isNotFoundError(error)) return <NotFoundView />;
  return null;
}
