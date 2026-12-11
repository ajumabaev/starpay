"use client";

import { useCallback, useState } from "react";

import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { showGiveawayEnterToast } from "@/lib/giveaway-enter-toast";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { getCurrentLocale } from "@/lib/locale-preference";
import { invalidateQueryCache } from "@/lib/query-cache";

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
      const locale = getCurrentLocale();
      try {
        const idempotencyKey =
          typeof crypto !== "undefined" && "randomUUID" in crypto
            ? crypto.randomUUID()
            : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
        const res = await apiFetch<GiveawayEnterResponse>(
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
        showGiveawayEnterToast(locale, {
          tickets,
          idempotent: Boolean(res.idempotent),
        });
        return true;
      } catch (error) {
        showApiErrorToast(error, locale);
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [giveawayId, submitting],
  );

  return { enter, submitting };
}