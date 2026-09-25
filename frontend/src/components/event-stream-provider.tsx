"use client";

import { ReactNode, useEffect, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  showOrderStatusToast,
  showRewardAutoCreditToast,
  showRewardClaimedToast,
  showWithdrawStatusToast,
} from "@/lib/api-errors";
import { startDomainEventStream, stopDomainEventStream, subscribeDomainEvents } from "@/lib/domain-events";
import {
  CRYPTO_OPERATION_STATUS_CHANGED,
  isDomainMutationSuppressed,
  isHomeDomainEvent,
  INVENTORY_CHANGED,
  ORDER_STATUS_CHANGED,
  REWARD_BALANCE_CHANGED,
  REWARD_CLAIMED,
  SPEND_GIFT_CLAIM_STATUS_CHANGED,
  SSE_CONNECTED,
  SUBSCRIPTION_STATUS_CHANGED,
} from "@/lib/domain-sync";
import { markQueryCacheStale } from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import { dictionaries } from "@/lib/i18n";

/**
 * Owns the SSE connection and applies careful global side-effects:
 * - wallet.balance_changed → debounced refreshMe, skip if local mutation just ran
 * - reward.balance_changed → soft-stale rewards + toast for auto referral credits + refreshMe
 * - reward.claimed → toast + soft-stale tasks/rewards
 * - crypto.operation_status_changed → withdraw outcome toast + soft-stale rewards
 * - order.status_changed → soft-stale orders/home + toast from event payload
 * - sse.connected → soft-stale orders/subscriptions only (reconnect resync)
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
    let rewardTimer: number | undefined;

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

      if (evt.event === REWARD_BALANCE_CHANGED) {
        markQueryCacheStale("rewards:");
        markQueryCacheStale("referral:");
        showRewardAutoCreditToast(localeRef.current, {
          amount:
            typeof evt.data?.amount === "string" || typeof evt.data?.amount === "number"
              ? evt.data.amount
              : null,
          entryType: typeof evt.data?.entry_type === "string" ? evt.data.entry_type : null,
          reason: typeof evt.data?.reason === "string" ? evt.data.reason : null,
        });
        window.clearTimeout(rewardTimer);
        rewardTimer = window.setTimeout(() => {
          void refreshMeRef.current().catch(() => undefined);
        }, 120);
        return;
      }

      if (evt.event === REWARD_CLAIMED) {
        markQueryCacheStale("rewards:");
        markQueryCacheStale("tasks:");
        markQueryCacheStale("referral:");
        showRewardClaimedToast(localeRef.current, {
          amount:
            typeof evt.data?.claimed_total === "string" || typeof evt.data?.claimed_total === "number"
              ? evt.data.claimed_total
              : null,
          count: typeof evt.data?.claimed_count === "number" ? evt.data.claimed_count : null,
        });
        window.clearTimeout(rewardTimer);
        rewardTimer = window.setTimeout(() => {
          void refreshMeRef.current().catch(() => undefined);
        }, 120);
        return;
      }

      if (evt.event === ORDER_STATUS_CHANGED) {
        showOrderStatusToast(localeRef.current, {
          status: String(evt.data?.status || ""),
          orderId: typeof evt.data?.order_id === "string" ? evt.data.order_id : "",
          failureCode: typeof evt.data?.failure_code === "string" ? evt.data.failure_code : "",
          reason: typeof evt.data?.reason === "string" ? evt.data.reason : "",
          riskReview: Boolean(evt.data?.risk_review),
        });
      }

      if (evt.event === CRYPTO_OPERATION_STATUS_CHANGED) {
        markQueryCacheStale("rewards:");
        showWithdrawStatusToast(localeRef.current, {
          status: String(evt.data?.status || ""),
          operationId: typeof evt.data?.operation_id === "string" ? evt.data.operation_id : "",
          failureCode: typeof evt.data?.failure_code === "string" ? evt.data.failure_code : "",
          riskReview: Boolean(evt.data?.risk_review),
        });
        if (!isDomainMutationSuppressed("rewards")) {
          window.clearTimeout(rewardTimer);
          rewardTimer = window.setTimeout(() => {
            void refreshMeRef.current().catch(() => undefined);
          }, 120);
        }
      }

      if (evt.event === SUBSCRIPTION_STATUS_CHANGED) {
        markQueryCacheStale("subscriptions:");
        markQueryCacheStale("orders:quote:");
        markQueryCacheStale("gifts:");
        const status = String(evt.data?.status || "");
        if (status === "paid") {
          const t = dictionaries[localeRef.current];
          showToast(t.subscriptionPaidToast, "success", 4000, "subscription:paid", false);
        }
      }

      if (evt.event === INVENTORY_CHANGED) {
        markQueryCacheStale("inventory:");
        markQueryCacheStale("nfts:");
        return;
      }

      if (evt.event === SPEND_GIFT_CLAIM_STATUS_CHANGED) {
        markQueryCacheStale("spend-gifts:");
        return;
      }

      if (evt.event === SSE_CONNECTED) {
        markQueryCacheStale("orders:list:");
        markQueryCacheStale("orders:detail:");
        markQueryCacheStale("subscriptions:");
        markQueryCacheStale("inventory:");
        markQueryCacheStale("nfts:");
        markQueryCacheStale("spend-gifts:");
        return;
      }
      if (evt.event === ORDER_STATUS_CHANGED) {
        markQueryCacheStale("orders:list:");
        markQueryCacheStale("orders:detail:");
        if (isHomeDomainEvent(evt.event)) {
          markQueryCacheStale("home:");
        }
      }
    });

    return () => {
      window.clearTimeout(walletTimer);
      window.clearTimeout(rewardTimer);
      unsub();
    };
  }, [user?.id]);

  return children;
}
