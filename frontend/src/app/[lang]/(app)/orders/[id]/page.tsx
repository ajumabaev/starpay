"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { isNotFoundError } from "@/lib/api-errors";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { isOrderAwaitingPayment, type Order } from "@/lib/orders";

/** Order detail UI removed — route to pay when possible, otherwise orders list. */
export default function OrderDetailRedirectPage() {
  const params = useParams<{ id: string }>();
  const orderId = params?.id;
  const router = useLocalizedRouter();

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
    if (!orderId || isNotFoundError(error)) {
      router.replace("/");
      return;
    }
    if (error) {
      router.replace("/");
      return;
    }
    if (!order) return;
    if (isOrderAwaitingPayment(order)) {
      router.replace(`/orders/${orderId}/pay`);
      return;
    }
    router.replace("/orders/all");
  }, [error, order, orderId, router]);

  return null;
}
