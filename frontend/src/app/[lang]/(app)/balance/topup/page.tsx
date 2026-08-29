"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { AmountNumpad } from "@/components/balance/amount-numpad";
import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { PageContainer } from "@/components/layout/page-section";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { createBalanceTopup, fetchBalanceTopupQuote } from "@/lib/balance";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatCrypto, formatFiat } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { formatInteger } from "@/lib/numbers";
import { newIdempotencyKey } from "@/lib/orders";
import { usePageOnboardingReady } from "@/lib/hooks/use-page-onboarding-ready";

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
  const [digits, setDigits] = useState("");
  /** Settled amount — help / errors / quote wait until typing pauses (buy-stars pattern). */
  const [committedDigits, setCommittedDigits] = useState("");
  const [quoteFiat, setQuoteFiat] = useState<string | null>(null);
  const [bounds, setBounds] = useState<{ min: number; max: number } | null>(null);
  const [quoteLoading, setQuoteLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const typingPending = digits !== committedDigits;

  const quantity = useMemo(() => {
    const n = Number(committedDigits);
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }, [committedDigits]);

  const quantityOk =
    quantity > 0 &&
    bounds != null &&
    quantity >= bounds.min &&
    quantity <= bounds.max;

  const { amountClass, starClass } = amountTypeScale((digits || "0").length);

  useEffect(() => {
    if (!digits) {
      setCommittedDigits("");
      return;
    }
    const timer = window.setTimeout(() => {
      setCommittedDigits(digits);
    }, QUOTE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [digits]);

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
  }, [locale, quantity, quantityOk, typingPending]);

  const onDigit = useCallback((digit: string) => {
    setDigits((prev) => {
      // Don't allow a leading / lone zero — amount starts from 1–9.
      if (!prev && digit === "0") return prev;
      const next = `${prev}${digit}`.replace(/^0+(?=\d)/, "");
      if (next.length > 6) return prev;
      return next;
    });
  }, []);

  const onBackspace = useCallback(() => {
    setDigits((prev) => prev.slice(0, -1));
  }, []);

  const onContinue = useCallback(async () => {
    if (typingPending || !quantityOk || submitting || quoteLoading || !quoteFiat) return;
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
    quantity,
    quantityOk,
    quoteFiat,
    quoteLoading,
    router,
    submitting,
    typingPending,
  ]);

  const rangeHint =
    bounds != null
      ? t.starsPlaceholder
          .replace("{min}", formatInteger(bounds.min))
          .replace("{max}", formatInteger(bounds.max))
      : null;

  /** Error only after typing settles; range hint always stays unless replaced by error. */
  const amountError =
    !typingPending && committedDigits && bounds && quantity > 0
      ? quantity < bounds.min
        ? t.amountTooLow
        : quantity > bounds.max
          ? t.amountTooHigh
          : null
      : null;

  const amountHelp = amountError || rangeHint;
  const amountEmpty = !digits;
  const displayAmount = digits ? formatInteger(Number(digits)) : "0";

  const canContinue =
    !typingPending && quantityOk && !!quoteFiat && !quoteLoading && !submitting;
  const showQuoteCard = !typingPending && quantityOk;

  usePageOnboardingReady("/balance/topup", bounds != null);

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
        {/* Fixed-height slot so amount above never jumps when quote appears. */}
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
                  quoteLoading ? (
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

        <button
          type="button"
          disabled={!canContinue}
          onClick={() => void onContinue()}
          data-onboard="balance-topup-cta"
          className={cn(
            "flex h-12 w-full items-center justify-center rounded-full",
            "bg-primary text-sm font-semibold text-primary-foreground",
            "transition hover:bg-primary-hover",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "disabled:pointer-events-none disabled:opacity-60",
          )}
        >
          {submitting ? <Spinner size={22} className="text-current" label={t.balanceTopUpCta} /> : t.balanceTopUpCta}
        </button>

        <div data-onboard="balance-topup-numpad">
          <AmountNumpad onDigit={onDigit} onBackspace={onBackspace} />
        </div>
      </div>
    </PageContainer>
  );
}
