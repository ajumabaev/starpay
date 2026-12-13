"use client";

import { useCallback, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { ActionSheet } from "@/components/ui/action-sheet";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { publishLocalDomainEvent } from "@/lib/domain-events";
import { REWARD_BALANCE_CHANGED } from "@/lib/domain-sync";
import { formatCrypto, shortUsername } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { markQueryCacheStale } from "@/lib/query-cache";
import {
  getRewardWithdrawDraft,
  resetRewardWithdrawDraft,
} from "@/lib/reward-withdraw-draft-store";
import type { CryptoOperation } from "@/lib/rewards";
import { showToast } from "@/lib/toast-store";

function DetailRow({
  label,
  value,
  valueClassName,
}: {
  label: string;
  value: ReactNode;
  valueClassName?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-3 py-2.5">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span
        className={cn(
          "min-w-0 break-all text-right text-xs font-medium text-foreground",
          valueClassName,
        )}
      >
        {value}
      </span>
    </div>
  );
}

type WithdrawConfirmSheetProps = {
  open: boolean;
  onClose: () => void;
  amount: string;
  destination: string;
  onSubmitted?: () => void;
};

export function WithdrawConfirmSheet({
  open,
  onClose,
  amount,
  destination,
  onSubmitted,
}: WithdrawConfirmSheetProps) {
  const { locale, refreshMe } = useAuth();
  const t = dictionaries[locale];
  const [submitting, setSubmitting] = useState(false);

  const destinationFull = destination.replace(/^@/, "");
  const destinationDisplay = shortUsername(destinationFull);

  const onSubmit = useCallback(async () => {
    if (submitting) return false;
    const draft = getRewardWithdrawDraft();
    if (!draft.idempotency_key) {
      showToast(t.actionFailed, "error", 3200, "withdraw-confirm:missing-key", false);
      onClose();
      return false;
    }
    setSubmitting(true);
    try {
      const op = await apiFetch<CryptoOperation>("/rewards/withdraw", {
        method: "POST",
        body: JSON.stringify({
          amount: draft.amount || amount,
          destination_address: draft.destination_address || destinationFull,
          idempotency_key: draft.idempotency_key,
        }),
      });
      if (!(op as { risk_review?: boolean }).risk_review) {
        showToast(
          t.withdrawToast_submitted,
          "success",
          3200,
          `withdraw-submitted:${op.id}`,
          false,
        );
      }
      markQueryCacheStale("rewards:");
      publishLocalDomainEvent(REWARD_BALANCE_CHANGED, { operation_id: op.id });
      void refreshMe().catch(() => undefined);
      resetRewardWithdrawDraft();
      onClose();
      onSubmitted?.();
      return true;
    } catch (error) {
      showApiErrorToast(error, locale);
      return false;
    } finally {
      setSubmitting(false);
    }
  }, [
    amount,
    destinationFull,
    locale,
    onClose,
    onSubmitted,
    refreshMe,
    submitting,
    t.actionFailed,
    t.withdrawToast_submitted,
  ]);

  const handleClose = () => {
    if (submitting) return;
    onClose();
  };

  return (
    <ActionSheet
      open={open}
      onClose={handleClose}
      title={t.withdrawPleaseConfirm}
      headerless
    >
      <div className="flex flex-col gap-6 px-1 pb-2 pt-1">
        <div className="flex flex-col items-center gap-3">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <StarsMark className="h-9 w-9" />
          </span>
          <h2 className="text-xl font-bold tracking-tight text-foreground">
            {t.withdrawPleaseConfirm}
          </h2>
        </div>

        <div className="divide-y divide-border-subtle">
          <DetailRow
            label={t.destination}
            value={
              <button
                type="button"
                onClick={() => copyWithFeedback(destinationFull, t.copied, t.actionFailed)}
                className="text-right text-xs font-medium text-primary hover:underline"
                aria-label={t.destination}
                title={destinationFull}
              >
                {destinationDisplay}
              </button>
            }
          />
          <DetailRow
            label={t.withdrawAmount}
            value={<StarsCryptoAmount amount={amount} className="text-xs font-medium" />}
          />
        </div>

        <SlideToConfirm
          label={t.slideToConfirm}
          confirmedLabel={t.confirmed}
          onConfirm={onSubmit}
          loading={submitting}
          resetKey={open}
        />
      </div>
    </ActionSheet>
  );
}
