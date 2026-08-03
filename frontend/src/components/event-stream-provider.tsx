"use client";

import { ReactNode, useEffect, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import { showOrderStatusToast } from "@/lib/api-errors";
import { startDomainEventStream, stopDomainEventStream, subscribeDomainEvents } from "@/lib/domain-events";
import {
  isDomainMutationSuppressed,
  isHomeDomainEvent,
  ORDER_STATUS_CHANGED,
  SSE_CONNECTED,
} from "@/lib/domain-sync";
import { markQueryCacheStale } from "@/lib/query-cache";

/**
 * Owns the SSE connection and applies careful global side-effects:
 * - wallet.balance_changed → debounced refreshMe, skip if local mutation just ran
 * - order.status_changed → soft-stale orders/home (keep data → no remount skeleton)
 * - sse.connected → soft-stale orders only (reconnect resync; never wipe cache)
 * - order.status_changed → toast from event payload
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
        markQueryCacheStale("wallet:");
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

      // Soft-stale only — hard delete made every Orders/Home remount flash skeletons.
      if (evt.event === SSE_CONNECTED) {
        markQueryCacheStale("orders:");
        return;
      }
      if (evt.event === ORDER_STATUS_CHANGED) {
        markQueryCacheStale("orders:");
        if (isHomeDomainEvent(evt.event)) {
          markQueryCacheStale("home:");
        }
      }
    });

    return () => {
      window.clearTimeout(walletTimer);
      unsub();
    };
  }, [user?.id]);

  return children;
}
