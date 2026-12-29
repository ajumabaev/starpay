"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { DiscountBadge } from "@/components/ui/discount-badge";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { BuyFormSkeleton, Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";
import { fetchQueryCache, isQueryCacheFresh } from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import {
  formatDiscountBadge,
  newIdempotencyKey,
  resolveVolumeDiscountPercent,
  type Asset,
  type Order,
  type Quote,
} from "@/lib/orders";
import {
  discountFromSubscriptionsMe,
  peekPremiumQuotesHydration,
  PREMIUM_QUOTE_MONTHS,
  premiumQuoteCacheKey,
} from "@/lib/quote-cache";

const QUOTE_DEBOUNCE_MS = 400;
const QUOTE_STALE_MS = 60_000;
/** Inventory / Fragment durations: 1 year → 6 months → 3 months. */
export const PREMIUM_MONTHS = PREMIUM_QUOTE_MONTHS;

const SHOP_PREMIUM_MONTHS = new Set([12, 6, 3, 1]);

function shopPremiumMonths(raw: number[] | undefined): number[] {
  if (Array.isArray(raw) && raw.length) {
    const next = raw.map(Number).filter((months) => SHOP_PREMIUM_MONTHS.has(months));
    if (next.length) return sortShopMonths(next);
  }
  return [...PREMIUM_QUOTE_MONTHS].sort((a, b) => a - b);
}

function sortShopMonths(months: number[]): number[] {
  return [...months].sort((a, b) => a - b);
}

async function fetchPremiumQuote(months: number, configVersion?: number | null): Promise<Quote> {
  return fetchQueryCache(premiumQuoteCacheKey(months, configVersion), () =>
    apiFetch<Quote>("/orders/quote", {
      method: "POST",
      body: JSON.stringify({
        asset: "PREMIUM",
        fiat_currency: "UZS",
        quantity: months,
      }),
    }),
  );
}

export function BuyPremiumForm({ assets }: { assets: Asset[] }) {
  const { locale, publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const fxRates = publicConfig;
  const configVersion = publicConfig?.config_version;
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });

  const premium = useMemo(
    () => assets.find((a) => a.symbol.toUpperCase() === "PREMIUM") || null,
    [assets],
  );
  const monthsOptions = useMemo(
    () => shopPremiumMonths(publicConfig?.premium_months),
    [publicConfig?.premium_months],
  );
  const defaultMonths = monthsOptions[0] ?? 3;

  const [selectedMonths, setSelectedMonths] = useState<number>(defaultMonths);
  /** Fiat amount (UZS) keyed by months — prices for every package row. */
  const [priceByMonths, setPriceByMonths] = useState<Partial<Record<number, string>>>(
    () => peekPremiumQuotesHydration(monthsOptions, configVersion).priceByMonths,
  );
  const [quoteByMonths, setQuoteByMonths] = useState<Partial<Record<number, Quote>>>(
    () => peekPremiumQuotesHydration(monthsOptions, configVersion).quoteByMonths,
  );
  const [quotesLoading, setQuotesLoading] = useState(
    () => peekPremiumQuotesHydration(monthsOptions, configVersion).missingCount > 0,
  );
  const [submitting, setSubmitting] = useState(false);
  const [submitAttempted, setSubmitAttempted] = useState(false);
  const quoteSeq = useRef(0);

  useEffect(() => {
    setSelectedMonths((current) => (monthsOptions.includes(current) ? current : defaultMonths));
  }, [monthsOptions, defaultMonths]);

  const liveQuote = quoteByMonths[selectedMonths] ?? null;

  const volumeTiers = publicConfig?.premium_volume_discounts;
  const subscriptionPercent =
    peekPremiumQuotesHydration(monthsOptions, configVersion).discountPercent ??
    discountFromSubscriptionsMe() ??
    0;

  /** Volume badge only — subscription discount lives elsewhere; quote fiat already stacks both. */
  const monthDiscountBadge = useCallback(
    (months: number) => {
      const quote = quoteByMonths[months];
      const volumePct =
        Number(quote?.volume_discount_percent) ||
        resolveVolumeDiscountPercent(volumeTiers, months);
      return formatDiscountBadge(volumePct);
    },
    [quoteByMonths, volumeTiers],
  );

  // Prefetch all package quotes once (Stars package list shows a price on every row).
  useEffect(() => {
    const seq = ++quoteSeq.current;
    let cancelled = false;

    const hydrated = peekPremiumQuotesHydration(monthsOptions, configVersion);
    if (Object.keys(hydrated.priceByMonths).length) {
      setPriceByMonths((prev) => ({ ...prev, ...hydrated.priceByMonths }));
      setQuoteByMonths((prev) => ({ ...prev, ...hydrated.quoteByMonths }));
    }

    let allFresh = hydrated.missingCount === 0;
    if (allFresh) {
      for (const months of monthsOptions) {
        if (!isQueryCacheFresh(premiumQuoteCacheKey(months, configVersion), QUOTE_STALE_MS)) {
          allFresh = false;
          break;
        }
      }
    }
    if (allFresh) {
      setQuotesLoading(false);
      return;
    }

    // Cache already painted prices — skip skeleton; only show loading when empty.
    setQuotesLoading(hydrated.missingCount > 0);
    const delay = hydrated.missingCount === 0 ? 0 : QUOTE_DEBOUNCE_MS;
    const timer = window.setTimeout(async () => {
      try {
        const results = await Promise.all(
          monthsOptions.map(async (months) => {
            const quote = await fetchPremiumQuote(months, configVersion);
            return [months, quote] as const;
          }),
        );
        if (cancelled || seq !== quoteSeq.current) return;
        const prices: Partial<Record<number, string>> = {};
        const quotes: Partial<Record<number, Quote>> = {};
        for (const [months, quote] of results) {
          prices[months] = quote.amount_fiat;
          quotes[months] = quote;
        }
        setPriceByMonths((prev) => ({ ...prev, ...prices }));
        setQuoteByMonths((prev) => ({ ...prev, ...quotes }));
      } catch (err) {
        if (cancelled || seq !== quoteSeq.current) return;
        showApiErrorToast(err, locale);
      } finally {
        if (!cancelled && seq === quoteSeq.current) setQuotesLoading(false);
      }
    }, delay);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // Prefetch when locale or App Config version changes (admin price edits bust quotes).
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional
  }, [locale, configVersion, monthsOptions]);

  // Skeleton only when no price has arrived yet (warm cache → first paint with prices).
  const pricesLoading =
    monthsOptions.every((m) => priceByMonths[m] == null) && quotesLoading;

  const canSubmit =
    !!premium &&
    recipient.valid &&
    // Prefer matching quote when present; still allow CTA if prices already hydrated.
    (liveQuote != null || Object.values(priceByMonths).some((p) => p != null)) &&
    !submitting;

  const onSubmit = useCallback(async () => {
    setSubmitAttempted(true);
    if (!canSubmit) {
      if (!recipient.valid) recipientRef.current?.validate();
      return;
    }
    setSubmitting(true);
    try {
      const order = await apiFetch<Order>("/orders", {
        method: "POST",
        body: JSON.stringify({
          asset: "PREMIUM",
          fiat_currency: "UZS",
          recipient: recipient.normalized,
          quantity: selectedMonths,
          idempotency_key: newIdempotencyKey(),
        }),
      });
      noteLocalDomainMutation(["orders", "home"]);
      showToast(t.orderCreated, "success", 3200, `order-created:${order.id}`, false);
      router.push(`/orders/${order.id}/success`);
    } catch (err) {
      showApiErrorToast(err, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    canSubmit,
    locale,
    recipient.normalized,
    recipient.valid,
    router,
    selectedMonths,
    t.orderCreated,
  ]);

  useBottomCta({
    label: t.buyCta,
    disabled: !canSubmit,
    loading: submitting,
    onClick: () => void onSubmit(),
  });

  if (!premium) {
    return <BuyFormSkeleton />;
  }

  return (
    <div className="flex flex-col gap-4">
      <div data-onboard="premium-recipient">
        <RecipientUsernameField
          ref={recipientRef}
          inputId="starpay-premium-username"
          forceError={submitAttempted}
          onStateChange={setRecipient}
          asset="PREMIUM"
          months={selectedMonths}
        />
      </div>

      <section data-onboard="premium-plans">
        <div className="mb-2 flex items-center gap-1.5">
          <p className="px-0.5 text-[12.5px] font-semibold text-foreground">{t.premiumMonthsLabel}</p>
          {subscriptionPercent > 0 ? (
            <DiscountBadge label={formatDiscountBadge(subscriptionPercent) ?? ""} />
          ) : null}
        </div>
        <div className="flex flex-col gap-2">
          {monthsOptions.map((months) => {
            const active = selectedMonths === months;
            const fiat = priceByMonths[months];
            const price = fiat ? formatUzsAsDisplay(fiat, currencyId, fxRates, locale) : null;
            const badge = monthDiscountBadge(months);
            return (
              <button
                key={months}
                type="button"
                onClick={() => setSelectedMonths(months)}
                className={cn(
                  "flex h-12 w-full items-center gap-[18px] rounded-full px-5 text-left transition active:scale-[0.99]",
                  active
                    ? "!border !border-solid !border-primary bg-primary/15"
                    : "!border !border-solid !border-surface bg-surface hover:bg-surface-hover",
                )}
              >
                <span
                  className={cn(
                    "flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border-2",
                    active ? "border-primary" : "border-muted",
                  )}
                  aria-hidden
                >
                  {active ? <span className="h-2.5 w-2.5 rounded-full bg-primary" /> : null}
                </span>
                <div className="flex flex-1 items-center justify-start gap-1.5">
                  <span
                    className={cn(
                      "min-w-0 text-[13px] font-semibold",
                      active ? "text-primary" : "text-foreground",
                    )}
                  >
                    {premiumPeriodLabel(t, months)}
                  </span>
                </div>
                {pricesLoading || !price ? (
                  <Skeleton className="h-5 w-20 shrink-0 rounded-full" />
                ) : (
                  <div className="flex shrink-0 items-center gap-1.5">
                    {badge ? (
                      <span
                        className={cn(
                          "shrink-0 rounded-full bg-red-600 px-2 py-0.5",
                          "text-[11px] font-semibold tabular-nums leading-none text-white",
                        )}
                      >
                        {badge}
                      </span>
                    ) : null}
                    <span
                      className={cn(
                        "text-[13px] font-medium",
                        active ? "text-primary" : "text-muted",
                      )}
                    >
                      {price}
                    </span>
                  </div>
                )}
              </button>
            );
          })}
        </div>
      </section>
    </div>
  );
}
