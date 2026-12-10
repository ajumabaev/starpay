"use client";

import { useCallback, useState } from "react";

import { apiFetch, ClientApiError } from "@/lib/api";
import { localizeApiError } from "@/lib/api-errors";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { getCurrentLocale } from "@/lib/locale-preference";
import { invalidateQueryCache } from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";

export type GiveawayEnterResponse = {
  ok: boolean;
  available: number;
  tickets_in_pool: number;
  your_tickets?: number;
  idempotent?: boolean;
};

export function useGiveawayEnter(giveawayId: string) {
  const [submitting, setSubmitting] = useState(false);

  const enter = useCallback(
    async (tickets: number) => {
      if (submitting) return false;
      setSubmitting(true);
      try {
        const idempotencyKey =
          typeof crypto !== "undefined" && "randomUUID" in crypto
            ? crypto.randomUUID()
            : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
        await apiFetch<GiveawayEnterResponse>(
          `/giveaways/${encodeURIComponent(giveawayId)}/enter`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ tickets, idempotency_key: idempotencyKey }),
          },
        );
        noteLocalDomainMutation(["wallet"]);
        invalidateQueryCache("giveaway-tickets:");
        invalidateQueryCache(`giveaways:detail:${giveawayId}`);
        invalidateQueryCache("giveaways:list:");
        return true;
      } catch (error) {
        const locale = getCurrentLocale();
        showToast(localizeApiError(error, locale), "error");
        if (error instanceof ClientApiError && error.code === "INSUFFICIENT_TICKETS") {
          invalidateQueryCache("giveaway-tickets:");
        }
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [giveawayId, submitting],
  );

  return { enter, submitting };
}