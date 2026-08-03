"use client";

import { ReactNode, useEffect, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import { showOrderStatusToast } from "@/lib/api-errors";
import { startDomainEventStream, stopDomainEventStream, subscribeDomainEvents } from "@/lib/domain-events";
import {
  isDomainMutationSuppressed,
  isHomeDomainEvent,
  isOrdersDomainEvent,
  ORDER_STATUS_CHANGED,
} from "@/lib/domain-sync";
import { invalidateQueryCache } from "@/lib/query-cache";

/**
 * Owns the SSE connection and applies careful global side-effects:
 * - wallet.balance_changed → debounced refreshMe, skip if local mutation just ran
 * - order.status_changed / sse.connected → invalidate orders/home caches (pages reload via hooks)
 * - order.status_changed → frontend decides toast (SSE only delivers the event)
 */
export function EventStreamProvider({ children }: { children: ReactNode }) {
  const { user, locale, refreshMe } = useAuth();
  const refreshMeRef = useRef(refreshMe);
  refreshMeRef.current = refreshMe;
  const localeRef = useRef(locale);
  localeRef.current = locale;

  useEffect(() => {
    if (!user) {
      stopDomainEventStream();
      return;
    }

    const stop = startDomainEventStream();
    return () => stop();
  }, [user?.id]);

  useEffect(() => {
    if (!user) return;

    let walletTimer: number | undefined;

    const unsub = subscribeDomainEvents((evt) => {
      if (evt.event === "wallet.balance_changed") {
        invalidateQueryCache("wallet:");
        if (isDomainMutationSuppressed("wallet")) return;
        window.clearTimeout(walletTimer);
        walletTimer = window.setTimeout(() => {
          void refreshMeRef.current().catch(() => undefined);
        }, 120);
        return;
      }

      if (evt.event === ORDER_STATUS_CHANGED) {
        showOrderStatusToast(localeRef.current, {
          status: String(evt.data?.status || ""),
          orderId: typeof evt.data?.order_id === "string" ? evt.data.order_id : "",
          failureCode: typeof evt.data?.failure_code === "string" ? evt.data.failure_code : "",
        });
      }

      if (isOrdersDomainEvent(evt.event)) {
        invalidateQueryCache("orders:");
      }
      if (isHomeDomainEvent(evt.event)) {
        invalidateQueryCache("home:");
      }
    });

    return () => {
      window.clearTimeout(walletTimer);
      unsub();
    };
  }, [user?.id]);

  return children;
}
