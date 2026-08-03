"use client";

import { useEffect, useRef } from "react";

import { subscribeDomainEvents } from "@/lib/domain-events";
import {
  isDomainMutationSuppressed,
  type DomainSyncScope,
} from "@/lib/domain-sync";
import { markQueryCacheStale } from "@/lib/query-cache";

type Options = {
  /** Skip reload briefly after a matching local mutation (SSE still invalidates cache). */
  scope?: DomainSyncScope;
  debounceMs?: number;
  /** Extra cache prefix to soft-stale when the event fires (keeps data for remounts). */
  invalidatePrefix?: string;
  /** Optional filter — return false to ignore this event. */
  shouldHandle?: (event: string, data: Record<string, unknown>) => boolean;
  /** When false, the subscription is idle (e.g. nav CTA not on a pay route). */
  enabled?: boolean;
};

/**
 * Debounced live reload for a mounted page when matching domain events arrive.
 * Coalesces bursts (e.g. rapid order.status_changed events).
 */
export function useDomainEventReload(
  events: readonly string[],
  reload: () => void | Promise<void>,
  options: Options = {},
) {
  const { scope, debounceMs = 180, invalidatePrefix, shouldHandle, enabled = true } = options;
  const reloadRef = useRef(reload);
  reloadRef.current = reload;
  const shouldHandleRef = useRef(shouldHandle);
  shouldHandleRef.current = shouldHandle;
  const eventSet = useRef(new Set(events));
  eventSet.current = new Set(events);

  useEffect(() => {
    if (!enabled) return;

    let timer: number | undefined;

    const unsub = subscribeDomainEvents((evt) => {
      if (!eventSet.current.has(evt.event)) return;
      if (shouldHandleRef.current && !shouldHandleRef.current(evt.event, evt.data || {})) {
        return;
      }

      if (invalidatePrefix) markQueryCacheStale(invalidatePrefix);

      // Local create briefly suppresses list refetch of the echo event
      // (pending_payment). Never suppress later fulfill statuses — payment can
      // match within the suppress window via HUMO backfill.
      if (scope && isDomainMutationSuppressed(scope)) {
        const status = String(evt.data?.status || "");
        const isCreateEcho =
          evt.event === "order.status_changed" &&
          (status === "pending_payment" || status === "quote" || status === "");
        const isSoftResync = evt.event === "sse.connected";
        if (isCreateEcho || isSoftResync) return;
      }

      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        void Promise.resolve(reloadRef.current()).catch(() => undefined);
      }, debounceMs);
    });

    return () => {
      window.clearTimeout(timer);
      unsub();
    };
  }, [debounceMs, enabled, invalidatePrefix, scope]);
}
