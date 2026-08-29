"use client";

import { Copy } from "@phosphor-icons/react";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { PageContainer } from "@/components/layout/page-section";
import { PaymentCard } from "@/components/orders/payment-card";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { PayPageSkeleton } from "@/components/ui/skeleton";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { cancelBalanceTopup, fetchBalanceTopup, type BalanceTopupOperation } from "@/lib/balance";
import {
  balanceTopupPaymentExpiresAt,
  isBalanceTopupAwaitingPayment,
} from "@/lib/balance-topup-ui";
import { isNotFoundError, showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import {
  CRYPTO_OPERATION_STATUS_CHANGED,
  REWARD_BALANCE_CHANGED,
  SSE_CONNECTED,
  noteLocalDomainMutation,
} from "@/lib/domain-sync";
import { formatFiat } from "@/lib/format";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { usePaymentExpiryReload } from "@/lib/hooks/use-payment-expiry-reload";
import { dictionaries } from "@/lib/i18n";
import { stripGrouping } from "@/lib/numbers";
import { copyWithFeedback } from "@/lib/copy";
import { showToast } from "@/lib/toast-store";

export default function BalanceTopupPayPage() {
  const params = useParams<{ id: string }>();
  const opId = params?.id;
  const { locale } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const skipExitToastRef = useRef(false);

  const fetcher = useCallback(() => {
    if (!opId) return Promise.reject(new Error("missing id"));
    return fetchBalanceTopup(opId);
  }, [opId]);

  const { data: op, loading, error, reload } = useCachedQuery<BalanceTopupOperation>(
    opId ? `balance:topup:${opId}` : null,
    fetcher,
    { staleMs: 30_000 },
  );

  useDomainEventReload(
    [CRYPTO_OPERATION_STATUS_CHANGED, REWARD_BALANCE_CHANGED, SSE_CONNECTED],
    reload,
    {
      scope: "rewards",
      debounceMs: 180,
      invalidatePrefix: opId ? `balance:topup:${opId}` : "balance:topup:",
      shouldHandle: (_event, data) => {
        if (!opId) return true;
        const eventOpId = data.operation_id;
        if (eventOpId == null || eventOpId === "") return true;
        return String(eventOpId) === opId;
      },
    },
  );

  usePaymentExpiryReload(balanceTopupPaymentExpiresAt(op), reload, Boolean(opId && isBalanceTopupAwaitingPayment(op)));

  useEffect(() => {
    if (!opId || isNotFoundError(error)) {
      router.replace("/balance");
      return;
    }
    if (error && !op) showApiErrorToast(error, locale);
  }, [error, locale, op, opId, router]);

  useEffect(() => {
    if (!op || !opId) return;
    if (op.status === "completed") {
      router.replace("/balance");
      return;
    }
    if (!isBalanceTopupAwaitingPayment(op)) {
      router.replace("/balance");
    }
  }, [op, opId, router]);

  useEffect(() => {
    if (!op || !opId) return;
    if (isBalanceTopupAwaitingPayment(op)) return;
    if (op.status === "completed") return;
    if (skipExitToastRef.current) return;
    if (op.status === "cancelled") {
      showToast(t.balanceTopUpExpiredToast, "warning", 3500, `topup-expired:${opId}`, false);
    }
  }, [op, opId, t.balanceTopUpExpiredToast]);

  useEffect(() => {
    if (!opId || isNotFoundError(error)) return;
    if (op && !isBalanceTopupAwaitingPayment(op)) return;
    const onVisible = () => {
      if (document.visibilityState === "visible") void reload();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", onVisible);
    };
  }, [error, op, opId, reload]);

  const awaiting = isBalanceTopupAwaitingPayment(op);
  const payment = op?.payment;
  const amountToPay = payment?.amount_to_pay || op?.amount_fiat || "";
  const currency = payment?.fiat_currency || op?.fiat_currency || "UZS";
  const card = payment?.card;

  const copyAmount = () => {
    copyWithFeedback(stripGrouping(String(amountToPay)), t.amountCopied, t.actionFailed);
  };

  const copyCard = useCallback(() => {
    const number = card?.number;
    if (!number) return;
    copyWithFeedback(number.replace(/\s|-/g, ""), t.cardCopied, t.actionFailed);
  }, [card?.number, t.actionFailed, t.cardCopied]);

  const onCancel = useCallback(async () => {
    if (!opId) return;
    skipExitToastRef.current = true;
    setCancelling(true);
    try {
      await cancelBalanceTopup(opId);
      noteLocalDomainMutation(["rewards"]);
      setCancelOpen(false);
      showToast(t.balanceTopUpCancelledToast, "success", 3200, `topup-cancel:${opId}`, false);
      router.replace("/balance");
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setCancelling(false);
    }
  }, [locale, opId, router, t.balanceTopUpCancelledToast]);

  useBottomCta({
    enabled: awaiting,
    label: t.payCopyCard,
    disabled: cancelling || cancelOpen || !card?.number,
    onClick: copyCard,
    secondary: {
      label: t.cancel,
      ariaLabel: t.cancel,
      disabled: cancelling,
      onClick: () => setCancelOpen(true),
    },
    secondaryFirst: true,
  });

  return (
    <PageContainer className="flex flex-col justify-center gap-[var(--space-section)]">
      {loading && !op ? (
        <PayPageSkeleton />
      ) : !op || !awaiting ? null : (
        <div className="flex flex-col gap-8">
          <div className="flex flex-col items-center gap-2">
            <p className="text-xs font-medium text-muted-foreground">{t.amount}</p>
            <div className="flex items-center justify-center">
              <button
                type="button"
                onClick={copyAmount}
                aria-label={t.payCopyAmount}
                className={cn(
                  "inline-flex items-center gap-2.5",
                  "rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                )}
              >
                <Copy size={24} weight="bold" className="shrink-0 text-primary" aria-hidden />
                <span className="text-4xl font-bold tracking-tight text-foreground">
                  {formatFiat(amountToPay, currency)}{" "}
                  <span className="text-xl font-semibold text-muted-foreground">{currency}</span>
                </span>
              </button>
            </div>
          </div>

          {card ? (
            <PaymentCard number={card.number} holderName={card.holder_name} last4={card.last4} />
          ) : null}

          <div className="rounded-[14px] bg-destructive/10 px-3 py-5">
            <p className="text-center text-sm font-semibold text-destructive">{t.payWarning}</p>
            <p className="mt-1.5 text-center text-xs text-muted-foreground">{t.payExactHint}</p>
          </div>
        </div>
      )}
      <ConfirmModal
        open={cancelOpen}
        onClose={() => {
          if (!cancelling) setCancelOpen(false);
        }}
        description={t.balanceTopUpCancelText}
        onConfirm={() => void onCancel()}
        loading={cancelling}
        confirmVariant="ghost"
      />
    </PageContainer>
  );
}
