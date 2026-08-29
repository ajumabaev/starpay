"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { AmountNumpad } from "@/components/balance/amount-numpad";
import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { PageContainer } from "@/components/layout/page-section";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import {
  cancelBalanceTopup,
  createBalanceTopup,
  fetchBalanceTopupQuote,
} from "@/lib/balance";
import {
  balanceTopupPaymentExpiresAt,
  isBalanceTopupAwaitingPayment,
} from "@/lib/balance-topup-ui";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatCrypto, formatFiat } from "@/lib/format";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";
import { usePaymentExpiryReload } from "@/lib/hooks/use-payment-expiry-reload";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { dictionaries } from "@/lib/i18n";
import { formatInteger } from "@/lib/numbers";
import { newIdempotencyKey } from "@/lib/orders";
import { showToast } from "@/lib/toast-store";

const QUOTE_DEBOUNCE_MS = 400;

function amountTypeScale(digitCount: number): { amountClass: string; starClass: string } {
  if (digitCount >= 6) return { amountClass: "text-4xl", starClass: "h-9 w-9" };
  if (digitCount >= 5) return { amountClass: "text-5xl", starClass: "h-10 w-10" };
  if (digitCount >= 4) return { amountClass: "text-6xl", starClass: "h-11 w-11" };
  return { amountClass: "text-7xl", starClass: "h-12 w-12" };
}

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 py-3.5">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span className="min-w-0 break-all text-right text-xs font-semibold text-foreground">
        {value}
      </span>
    </div>
  );
}

export default function BalanceTopupPage() {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const { data: rewards, reload: reloadRewards } = useRewardsBalance();
  const pendingTopup = isBalanceTopupAwaitingPayment(rewards?.pending_topup)
    ? rewards?.pending_topup ?? null
    : null;
  const pendingLocked = Boolean(pendingTopup);

  const [digits, setDigits] = useState("");
  /** Settled amount — help / errors / quote wait until typing pauses (buy-stars pattern). */
  const [committedDigits, setCommittedDigits] = useState("");
  const [quoteFiat, setQuoteFiat] = useState<string | null>(null);
  const [bounds, setBounds] = useState<{ min: number; max: number } | null>(null);
  const [quoteLoading, setQuoteLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const hadPendingRef = useRef(false);
  const skipPendingExitToastRef = useRef(false);

  usePaymentExpiryReload(
    balanceTopupPaymentExpiresAt(pendingTopup),
    () => void reloadRewards(),
    pendingLocked,
  );

  useEffect(() => {
    if (pendingLocked) {
      hadPendingRef.current = true;
      return;
    }
    if (!hadPendingRef.current) return;
    hadPendingRef.current = false;
    if (skipPendingExitToastRef.current) {
      skipPendingExitToastRef.current = false;
      return;
    }
    showToast(t.balanceTopUpExpiredToast, "warning", 3500, "topup-expired:page", false);
  }, [pendingLocked, t.balanceTopUpExpiredToast]);

  const typingPending = digits !== committedDigits;

  const quantity = useMemo(() => {
    if (pendingTopup) {
      return Number(pendingTopup.quantity || pendingTopup.amount) || 0;
    }
    const n = Number(committedDigits);
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }, [committedDigits, pendingTopup]);

  const quantityOk =
    quantity > 0 &&
    (pendingLocked ||
      (bounds != null && quantity >= bounds.min && quantity <= bounds.max));

  const displayDigits = pendingTopup
    ? String(pendingTopup.quantity || pendingTopup.amount || "")
    : digits;
  const { amountClass, starClass } = amountTypeScale((displayDigits || "0").length);

  useEffect(() => {
    if (pendingLocked) return;
    if (!digits) {
      setCommittedDigits("");
      return;
    }
    const timer = window.setTimeout(() => {
      setCommittedDigits(digits);
    }, QUOTE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [digits, pendingLocked]);

  useEffect(() => {
    let cancelled = false;
    void fetchBalanceTopupQuote(50)
      .then((q) => {
        if (cancelled) return;
        setBounds({ min: q.min_quantity, max: q.max_quantity });
      })
      .catch((err) => {
        if (!cancelled) showApiErrorToast(err, locale);
      });
    return () => {
      cancelled = true;
    };
  }, [locale]);

  useEffect(() => {
    if (pendingLocked) return;
    if (typingPending) return;
    if (!quantityOk) {
      setQuoteFiat(null);
      setQuoteLoading(false);
      return;
    }
    setQuoteLoading(true);
    void fetchBalanceTopupQuote(quantity)
      .then((q) => {
        setQuoteFiat(q.amount_fiat);
        setBounds({ min: q.min_quantity, max: q.max_quantity });
      })
      .catch((err) => {
        setQuoteFiat(null);
        showApiErrorToast(err, locale);
      })
      .finally(() => setQuoteLoading(false));
  }, [locale, pendingLocked, quantity, quantityOk, typingPending]);

  const onDigit = useCallback(
    (digit: string) => {
      if (pendingLocked) return;
      setDigits((prev) => {
        if (!prev && digit === "0") return prev;
        const next = `${prev}${digit}`.replace(/^0+(?=\d)/, "");
        if (next.length > 6) return prev;
        return next;
      });
    },
    [pendingLocked],
  );

  const onBackspace = useCallback(() => {
    if (pendingLocked) return;
    setDigits((prev) => prev.slice(0, -1));
  }, [pendingLocked]);

  const onCreateTopup = useCallback(async () => {
    if (pendingLocked || typingPending || !quantityOk || submitting || quoteLoading || !quoteFiat) {
      return;
    }
    setSubmitting(true);
    try {
      const op = await createBalanceTopup(quantity, newIdempotencyKey());
      noteLocalDomainMutation(["rewards"]);
      router.push(`/balance/topup/${op.id}/pay`);
    } catch (err) {
      showApiErrorToast(err, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    locale,
    pendingLocked,
    quantity,
    quantityOk,
    quoteFiat,
    quoteLoading,
    router,
    submitting,
    typingPending,
  ]);

  const onResumePending = useCallback(() => {
    if (!pendingTopup) return;
    router.push(`/balance/topup/${pendingTopup.id}/pay`);
  }, [pendingTopup, router]);

  const onCancelPending = useCallback(async () => {
    if (!pendingTopup) return;
    skipPendingExitToastRef.current = true;
    setCancelling(true);
    try {
      await cancelBalanceTopup(pendingTopup.id);
      noteLocalDomainMutation(["rewards"]);
      setCancelOpen(false);
      showToast(t.balanceTopUpCancelledToast, "success", 3200, `topup-cancel:${pendingTopup.id}`, false);
      void reloadRewards();
    } catch (err) {
      showApiErrorToast(err, locale);
    } finally {
      setCancelling(false);
    }
  }, [locale, pendingTopup, reloadRewards, t.balanceTopUpCancelledToast]);

  const rangeHint =
    bounds != null
      ? t.starsPlaceholder
          .replace("{min}", formatInteger(bounds.min))
          .replace("{max}", formatInteger(bounds.max))
      : null;

  const amountError =
    pendingLocked || typingPending || !committedDigits || !bounds || quantity <= 0
      ? null
      : quantity < bounds.min
        ? t.amountTooLow
        : quantity > bounds.max
          ? t.amountTooHigh
          : null;

  const amountHelp = pendingLocked ? t.balanceTopUpPendingTitle : amountError || rangeHint;
  const amountEmpty = !displayDigits;
  const displayAmount = displayDigits ? formatInteger(Number(displayDigits)) : "0";

  const lockedQuoteFiat =
    pendingTopup?.payment?.amount_to_pay || pendingTopup?.amount_fiat || null;
  const lockedCurrency =
    pendingTopup?.payment?.fiat_currency || pendingTopup?.fiat_currency || "UZS";

  const canContinue = pendingLocked
    ? !cancelling
    : !typingPending && quantityOk && !!quoteFiat && !quoteLoading && !submitting;
  const showQuoteCard = pendingLocked || (!typingPending && quantityOk);

  usePageOnboardingReady("/balance/topup", (bounds != null || pendingLocked) && !pendingLocked);

  return (
    <PageContainer className="flex min-h-0 flex-1 flex-col !pb-3 !pt-4">
      <div className="flex flex-1 flex-col items-center justify-center gap-2 px-2" data-onboard="balance-topup-amount">
        <div className="flex items-center justify-center gap-2.5">
          <span
            className={cn(
              "font-semibold tabular-nums tracking-tight transition-[font-size,color]",
              amountClass,
              amountEmpty ? "text-muted-foreground" : "text-foreground",
            )}
          >
            {displayAmount}
          </span>
          <StarsMark
            className={cn(
              "shrink-0 transition-[width,height,opacity]",
              starClass,
              amountEmpty && "opacity-50",
            )}
            aria-hidden
          />
        </div>
        <p
          className={cn(
            "min-h-4 text-center text-[12.5px] leading-4",
            amountError ? "text-destructive" : "text-muted-foreground",
            !amountHelp && "invisible",
          )}
          aria-live="polite"
        >
          {amountHelp || "\u00a0"}
        </p>
      </div>

      <div className="mt-auto flex flex-col gap-3 pt-4">
        <div className="min-h-[6.75rem]">
          {showQuoteCard ? (
            <div className="rounded-[12px] bg-surface px-3 divide-y divide-border-subtle">
              <DetailRow
                label={t.youReceive}
                value={`${formatCrypto(String(quantity))} ${t.starsUnit}`}
              />
              <DetailRow
                label={t.youPay}
                value={
                  pendingLocked ? (
                    lockedQuoteFiat ? (
                      `${formatFiat(lockedQuoteFiat, lockedCurrency)} ${lockedCurrency}`
                    ) : (
                      "—"
                    )
                  ) : quoteLoading ? (
                    <Skeleton className="ml-auto h-3.5 w-24 rounded-full" />
                  ) : quoteFiat ? (
                    `${formatFiat(quoteFiat, "UZS")} UZS`
                  ) : (
                    "—"
                  )
                }
              />
            </div>
          ) : null}
        </div>

        {pendingLocked ? (
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setCancelOpen(true)}
              disabled={cancelling}
              className={cn(
                "flex h-12 min-w-0 flex-1 items-center justify-center rounded-full",
                "bg-surface-elevated text-sm font-semibold text-foreground",
                "transition hover:bg-surface-hover",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                "disabled:pointer-events-none disabled:opacity-60",
              )}
            >
              {t.cancel}
            </button>
            <button
              type="button"
              disabled={!canContinue}
              onClick={onResumePending}
              data-onboard="balance-topup-cta"
              className={cn(
                "flex h-12 min-w-0 flex-1 items-center justify-center rounded-full",
                "bg-primary text-sm font-semibold text-primary-foreground",
                "transition hover:bg-primary-hover",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                "disabled:pointer-events-none disabled:opacity-60",
              )}
            >
              {t.balanceTopUpCta}
            </button>
          </div>
        ) : (
          <button
            type="button"
            disabled={!canContinue}
            onClick={() => void onCreateTopup()}
            data-onboard="balance-topup-cta"
            className={cn(
              "flex h-12 w-full items-center justify-center rounded-full",
              "bg-primary text-sm font-semibold text-primary-foreground",
              "transition hover:bg-primary-hover",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              "disabled:pointer-events-none disabled:opacity-60",
            )}
          >
            {submitting ? (
              <Spinner size={22} className="text-current" label={t.balanceTopUpCta} />
            ) : (
              t.balanceTopUpCta
            )}
          </button>
        )}

        <div data-onboard="balance-topup-numpad">
          <AmountNumpad
            onDigit={onDigit}
            onBackspace={onBackspace}
            disabled={pendingLocked || submitting || cancelling}
          />
        </div>
      </div>

      <ConfirmModal
        open={cancelOpen}
        onClose={() => {
          if (!cancelling) setCancelOpen(false);
        }}
        description={t.balanceTopUpCancelText}
        onConfirm={() => void onCancelPending()}
        loading={cancelling}
        confirmVariant="ghost"
      />
    </PageContainer>
  );
}
