"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { PageContainer } from "@/components/layout/page-section";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { copyWithFeedback } from "@/lib/copy";
import { publishLocalDomainEvent } from "@/lib/domain-events";
import { REWARD_BALANCE_CHANGED } from "@/lib/domain-sync";
import { formatCrypto } from "@/lib/format";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useRewardWithdrawDraft } from "@/lib/hooks/use-reward-withdraw-draft";
import { dictionaries } from "@/lib/i18n";
import { isValidTelegramUsername } from "@/lib/orders";
import { markQueryCacheStale } from "@/lib/query-cache";
import {
  isRewardWithdrawDraftReady,
  resetRewardWithdrawDraft,
} from "@/lib/reward-withdraw-draft-store";
import type { CryptoOperation } from "@/lib/rewards";
import { showToast } from "@/lib/toast-store";

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-4">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span className="min-w-0 break-all text-right text-xs font-semibold text-foreground">
        {value}
      </span>
    </div>
  );
}

export default function WithdrawConfirmPage() {
  const { locale, refreshMe } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const draft = useRewardWithdrawDraft();
  const [submitting, setSubmitting] = useState(false);

  const ready =
    isRewardWithdrawDraftReady(draft) && isValidTelegramUsername(draft.destination_address);

  useEffect(() => {
    if (!ready) {
      router.replace("/rewards/withdraw");
    }
  }, [ready, router]);

  const onSubmit = useCallback(async () => {
    if (submitting) return;
    if (!draft.idempotency_key) {
      showToast(t.actionFailed, "error", 3200, "withdraw-confirm:missing-key", false);
      router.replace("/rewards/withdraw");
      return;
    }
    setSubmitting(true);
    try {
      const op = await apiFetch<CryptoOperation>("/rewards/withdraw", {
        method: "POST",
        body: JSON.stringify({
          amount: draft.amount,
          destination_address: draft.destination_address,
          idempotency_key: draft.idempotency_key,
        }),
      });
      showToast(
        t.withdrawToast_submitted,
        "success",
        3200,
        `withdraw-submitted:${op.id}`,
        false,
      );
      // Hold already debited available on the server — refresh immediately (don't wait for SSE).
      markQueryCacheStale("rewards:");
      publishLocalDomainEvent(REWARD_BALANCE_CHANGED, { operation_id: op.id });
      void refreshMe().catch(() => undefined);
      resetRewardWithdrawDraft();
      // Completed/failed toast comes from SSE crypto.operation_status_changed.
      router.replace("/rewards/withdraw");
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    draft.amount,
    draft.destination_address,
    draft.idempotency_key,
    locale,
    refreshMe,
    router,
    submitting,
    t.actionFailed,
    t.withdrawToast_submitted,
  ]);

  useBottomCta({
    enabled: ready,
    label: t.confirm,
    disabled: !ready || submitting,
    loading: submitting,
    onClick: onSubmit,
  });

  if (!ready) return null;

  const copyAddress = () => {
    copyWithFeedback(draft.destination_address, t.copied, t.actionFailed);
  };

  return (
    <PageContainer className="flex-1 flex justify-center flex-col gap-[var(--space-section)]">
      <div className="flex flex-col gap-6 pb-4">
        <div className="flex flex-col items-center gap-3">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <StarsMark className="h-9 w-9" />
          </span>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            {t.withdrawPleaseConfirm}
          </h1>
        </div>

        <div className="rounded-[12px] bg-surface px-3 divide-y divide-border-subtle">
          <DetailRow
            label={t.withdrawAmount}
            value={`${formatCrypto(draft.amount)} ${t.starsUnit}`}
          />
          <DetailRow
            label={t.destination}
            value={
              <button
                type="button"
                className="text-right font-mono text-xs text-primary hover:underline"
                onClick={copyAddress}
                aria-label={t.copied}
              >
                @{draft.destination_address.replace(/^@/, "")}
              </button>
            }
          />
        </div>
      </div>
    </PageContainer>
  );
}
