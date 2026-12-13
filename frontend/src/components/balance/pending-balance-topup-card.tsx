"use client";

import { useCallback, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { cancelBalanceTopup, type BalanceTopupOperation } from "@/lib/balance";
import {
  balanceTopupPaymentExpiresAt,
  isBalanceTopupAwaitingPayment,
} from "@/lib/balance-topup-ui";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { getFiatShortLabel } from "@/lib/currency-labels";
import { formatCrypto, formatFiat } from "@/lib/format";
import { usePaymentExpiryReload } from "@/lib/hooks/use-payment-expiry-reload";
import { dictionaries } from "@/lib/i18n";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import { showToast } from "@/lib/toast-store";

export function PendingBalanceTopupCard({
  topup,
  onChanged,
  compact = false,
}: {
  topup: BalanceTopupOperation;
  onChanged?: () => void;
  /** Inline action row only (balance page banner). */
  compact?: boolean;
}) {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const paymentMethods = resolvePaymentMethods(publicConfig);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const amountToPay = topup.payment?.amount_to_pay || topup.amount_fiat || "";
  const currency = topup.payment?.fiat_currency || topup.fiat_currency || "UZS";
  const canPay = isBalanceTopupAwaitingPayment(topup);
  const canCancel = topup.can_cancel ?? canPay;

  usePaymentExpiryReload(balanceTopupPaymentExpiresAt(topup), () => onChanged?.(), canPay);

  const onContinue = useCallback(() => {
    if (!canPay) return;
    void startPayFlow(
      {
        kind: "topup",
        id: topup.id,
        amount: String(topup.amount_fiat || amountToPay || "0"),
        currency,
        payPath: `/balance/topup/${topup.id}/pay`,
      },
      paymentMethods,
      (path) => router.push(path),
    );
  }, [amountToPay, canPay, currency, paymentMethods, router, topup.amount_fiat, topup.id]);

  const onCancel = useCallback(async () => {
    setCancelling(true);
    try {
      await cancelBalanceTopup(topup.id);
      noteLocalDomainMutation(["rewards"]);
      setConfirmOpen(false);
      showToast(t.balanceTopUpCancelledToast, "success", 3200, `topup-cancel:${topup.id}`, false);
      onChanged?.();
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setCancelling(false);
    }
  }, [locale, onChanged, t.balanceTopUpCancelledToast, topup.id]);

  const actionRow = (
    <div className="flex gap-2">
      {canCancel ? (
        <button
          type="button"
          onClick={() => setConfirmOpen(true)}
          disabled={cancelling}
          className={cn(
            "flex h-11 min-w-0 flex-1 items-center justify-center rounded-full",
            "bg-surface-elevated text-sm font-semibold text-foreground",
            "transition hover:bg-surface-hover",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "disabled:pointer-events-none disabled:opacity-60",
          )}
        >
          {t.cancel}
        </button>
      ) : null}
      {canPay ? (
        <button
          type="button"
          onClick={onContinue}
          disabled={cancelling}
          className={cn(
            "flex h-11 min-w-0 flex-1 items-center justify-center rounded-full",
            "bg-primary text-sm font-semibold text-primary-foreground",
            "transition hover:bg-primary-hover",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "disabled:pointer-events-none disabled:opacity-60",
          )}
        >
          {t.balanceTopUpCta}
        </button>
      ) : null}
    </div>
  );

  if (compact) {
    return (
      <>
        <article className="rounded-[12px] bg-surface px-3 py-3.5">
          <p className="text-sm font-semibold text-foreground">{t.balanceTopUpPendingTitle}</p>
          <p className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
            <StarsCryptoAmount
              amount={topup.quantity || topup.amount}
              iconClassName="h-3.5 w-3.5"
              className="text-xs text-muted-foreground"
            />
            <span aria-hidden>·</span>
            <span>
              {formatFiat(amountToPay, currency)} {getFiatShortLabel(locale, currency)}
            </span>
          </p>
          <div className="mt-3">{actionRow}</div>
        </article>
        <ConfirmModal
          open={confirmOpen}
          onClose={() => {
            if (!cancelling) setConfirmOpen(false);
          }}
          description={t.balanceTopUpCancelText}
          onConfirm={() => void onCancel()}
          loading={cancelling}
        />
      </>
    );
  }

  return (
    <>
      <div className="flex flex-col gap-6">
        <div className="flex flex-col items-center gap-2">
          <p className="text-xs font-medium text-muted-foreground">{t.balanceTopUpPendingTitle}</p>
          <p className="flex items-center gap-2 text-4xl font-semibold tabular-nums tracking-tight text-foreground">
            <span>{formatCrypto(String(topup.quantity || topup.amount))}</span>
            <StarsMark className="h-8 w-8" aria-hidden />
          </p>
          <p className="text-sm text-muted-foreground">
            {formatFiat(amountToPay, currency)} {getFiatShortLabel(locale, currency)}
          </p>
        </div>
        {actionRow}
      </div>
      <ConfirmModal
        open={confirmOpen}
        onClose={() => {
          if (!cancelling) setConfirmOpen(false);
        }}
        description={t.balanceTopUpCancelText}
        onConfirm={() => void onCancel()}
        loading={cancelling}
      />
    </>
  );
}
