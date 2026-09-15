"use client";

import { CaretDown, CaretUp, X } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import {
  RecipientUsernameField,
  type RecipientUsernameFieldHandle,
  type RecipientUsernameState,
} from "@/components/shared/recipient-username-field";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { BuyFormSkeleton, Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast, showRiskReviewToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useBottomCta } from "@/lib/hooks/use-bottom-cta";
import { dictionaries } from "@/lib/i18n";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";
import {
  fetchQueryCache,
  isQueryCacheFresh,
  peekQueryCache,
} from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import {
  applyStackedDiscounts,
  formatDiscountBadge,
  newIdempotencyKey,
  quoteRates,
  resolveVolumeDiscountPercent,
  type Asset,
  type Order,
  type Quote,
  type StarsPackage,
} from "@/lib/orders";
import {
  discountFromSubscriptionsMe,
  peekStarsQuoteHydration,
  starsQuoteCacheKey,
} from "@/lib/quote-cache";

const QUOTE_DEBOUNCE_MS = 400;
const QUOTE_STALE_MS = 60_000;
const PACKAGES_COLLAPSED = 3;
/** Collapsed package strip — prefer these quantities when present. */
const PACKAGES_COLLAPSED_QTY = [50, 500, 2500];

function defaultStarsQty(packages: StarsPackage[], minQty: number): number {
  const def = packages.find((p) => p.is_default) || packages[0];
  return def?.quantity ?? minQty;
}

export function BuyStarsForm({
  assets,
  packages,
}: {
  assets: Asset[];
  packages: StarsPackage[];
}) {
  const { locale, publicConfig } = useAuth();
  const configVersion = publicConfig?.config_version;
  const { currencyId } = useAppCurrency();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const fxRates = publicConfig;
  const recipientRef = useRef<RecipientUsernameFieldHandle>(null);
  const [recipient, setRecipient] = useState<RecipientUsernameState>({
    username: "",
    normalized: "",
    valid: false,
    checking: false,
  });

  const stars = useMemo(
    () => assets.find((a) => a.symbol === "STARS") || assets[0] || null,
    [assets],
  );

  const minQty = Math.max(50, Number(stars?.min_buy_amount || 50));
  const maxQty = Math.max(minQty, Number(stars?.max_buy_amount || 3000));

  const defaultPackageQty = useMemo(
    () => defaultStarsQty(packages, minQty),
    [packages, minQty],
  );

  const [customQty, setCustomQty] = useState("");
  /** Settled custom qty — validation / price / quote wait until typing pauses. */
  const [committedCustomQty, setCommittedCustomQty] = useState("");
  const [selectedPackage, setSelectedPackage] = useState<number | null>(defaultPackageQty);
  const [packagesExpanded, setPackagesExpanded] = useState(false);
  const [liveQuote, setLiveQuote] = useState<Quote | null>(
    () => peekStarsQuoteHydration(defaultStarsQty(packages, minQty), configVersion).liveQuote,
  );
  const [quoteByQty, setQuoteByQty] = useState<Partial<Record<number, Quote>>>(() => {
    const qty = defaultStarsQty(packages, minQty);
    const q = peekStarsQuoteHydration(qty, configVersion).liveQuote;
    return q ? { [qty]: q } : {};
  });
  /** Sticky pay-rate so package list never re-skeletons while typing / re-quoting. */
  const [anchorUzsPerStar, setAnchorUzsPerStar] = useState<number | null>(
    () => peekStarsQuoteHydration(defaultStarsQty(packages, minQty), configVersion).anchorUzsPerStar,
  );
  const [quoteLoading, setQuoteLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitAttempted, setSubmitAttempted] = useState(false);

  const quoteSeq = useRef(0);

  useEffect(() => {
    setSelectedPackage(defaultPackageQty);
    setCustomQty("");
    setCommittedCustomQty("");
  }, [defaultPackageQty]);

  // Admin price / volume edits bump config_version — drop sticky retail so packages re-anchor.
  useEffect(() => {
    setAnchorUzsPerStar(null);
  }, [configVersion]);

  // Commit custom amount after typing pause (packages apply immediately).
  useEffect(() => {
    if (selectedPackage != null) {
      setCommittedCustomQty("");
      return;
    }
    if (!customQty.trim()) {
      setCommittedCustomQty("");
      return;
    }
    const timer = window.setTimeout(() => {
      setCommittedCustomQty(customQty);
    }, QUOTE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [customQty, selectedPackage]);

  const quantity = useMemo(() => {
    if (selectedPackage != null) return selectedPackage;
    const n = Number(stripGrouping(committedCustomQty).trim());
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }, [selectedPackage, committedCustomQty]);

  const quantityValid = quantity >= minQty && quantity <= maxQty;

  /** Still typing — hide price / errors until debounce settles. */
  const customQtyPending =
    selectedPackage == null &&
    stripGrouping(customQty).trim() !== stripGrouping(committedCustomQty).trim();

  const applyLiveQuote = useCallback((quote: Quote) => {
    setLiveQuote(quote);
    const qty = Number(quote.quantity || quote.amount_crypto);
    if (Number.isFinite(qty) && qty > 0) {
      setQuoteByQty((prev) => ({ ...prev, [qty]: quote }));
    }
    const rates = quoteRates(quote);
    // Sticky retail anchor — package list prices must not jump on selection.
    if (rates) {
      setAnchorUzsPerStar((prev) => (prev == null ? rates.displayRate : prev));
    }
  }, []);

  // List prices always use the sticky retail anchor (not the selected quote).
  const retailUzsPerStar = anchorUzsPerStar;

  const subscriptionPercent = useMemo(() => {
    const fromQuote = Number(liveQuote?.subscription_discount_percent);
    if (Number.isFinite(fromQuote) && fromQuote > 0) return fromQuote;
    // Warm subscriptions:me so package prices stack sub discount before first quote.
    return discountFromSubscriptionsMe() ?? 0;
  }, [liveQuote]);

  const volumeTiers = publicConfig?.stars_volume_discounts;

  const formatPackagePrice = useCallback(
    (qty: number) => {
      if (retailUzsPerStar == null) return null;
      const volumePct = resolveVolumeDiscountPercent(volumeTiers, qty);
      const uzs = applyStackedDiscounts(
        retailUzsPerStar * qty,
        volumePct,
        subscriptionPercent,
      );
      return formatUzsAsDisplay(uzs, currencyId, fxRates);
    },
    [retailUzsPerStar, volumeTiers, subscriptionPercent, currencyId, fxRates],
  );

  /** Volume badge only — subscription discount is shown elsewhere; prices still stack both. */
  const packageDiscountBadge = useCallback(
    (qty: number) => formatDiscountBadge(resolveVolumeDiscountPercent(volumeTiers, qty)),
    [volumeTiers],
  );

  /** Skeleton package prices only until the first rate arrives — never on re-quote. */
  const pricesLoading = retailUzsPerStar == null;

  const starsPlaceholder = t.starsPlaceholder
    .replace("{min}", formatInteger(minQty))
    .replace("{max}", formatInteger(maxQty));

  const matchingQuote =
    (quantityValid ? quoteByQty[quantity] : null) ??
    (liveQuote && Number(liveQuote.quantity || liveQuote.amount_crypto) === quantity
      ? liveQuote
      : null);

  const customDiscountBadge = useMemo(() => {
    if (customQtyPending || !committedCustomQty.trim() || !quantityValid) return "";
    const volumePct =
      Number(matchingQuote?.volume_discount_percent) ||
      resolveVolumeDiscountPercent(volumeTiers, quantity);
    return formatDiscountBadge(volumePct);
  }, [
    customQtyPending,
    committedCustomQty,
    quantityValid,
    matchingQuote,
    volumeTiers,
    quantity,
  ]);

  const customPriceLabel = useMemo(() => {
    if (customQtyPending || !committedCustomQty.trim()) return "";
    if (!quantityValid) return "";
    if (matchingQuote) {
      return formatUzsAsDisplay(matchingQuote.amount_fiat, currencyId, fxRates);
    }
    if (retailUzsPerStar != null) {
      const volumePct = resolveVolumeDiscountPercent(volumeTiers, quantity);
      const uzs = applyStackedDiscounts(
        retailUzsPerStar * quantity,
        volumePct,
        subscriptionPercent,
      );
      return formatUzsAsDisplay(uzs, currencyId, fxRates);
    }
    return "";
  }, [
    customQtyPending,
    committedCustomQty,
    quantityValid,
    matchingQuote,
    quantity,
    retailUzsPerStar,
    volumeTiers,
    subscriptionPercent,
    currencyId,
    fxRates,
  ]);

  // Quote when quantity is valid (cached per quantity).
  // Custom qty is already debounced via committedCustomQty; packages apply immediately.
  // Keep the last quote/rate on invalid input so package prices do not flash skeleton.
  useEffect(() => {
    if (!quantityValid) {
      setQuoteLoading(false);
      return;
    }
    const cacheKey = starsQuoteCacheKey(quantity, configVersion);
    const cached = peekQueryCache<Quote>(cacheKey) ?? quoteByQty[quantity];
    if (cached && isQueryCacheFresh(cacheKey, QUOTE_STALE_MS)) {
      applyLiveQuote(cached);
      setQuoteLoading(false);
      return;
    }
    if (cached) {
      applyLiveQuote(cached);
      setQuoteLoading(false);
    }

    const seq = ++quoteSeq.current;
    if (!cached) setQuoteLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const quote = await fetchQueryCache(cacheKey, () =>
          apiFetch<Quote>("/orders/quote", {
            method: "POST",
            body: JSON.stringify({
              asset: "STARS",
              fiat_currency: "UZS",
              quantity,
            }),
          }),
        );
        if (seq !== quoteSeq.current) return;
        applyLiveQuote(quote);
      } catch (err) {
        if (seq !== quoteSeq.current) return;
        showApiErrorToast(err, locale);
      } finally {
        if (seq === quoteSeq.current) setQuoteLoading(false);
      }
    }, 0);
    return () => window.clearTimeout(timer);
    // quoteByQty intentionally omitted — we only seed from it, not re-run on map writes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quantity, quantityValid, applyLiveQuote, locale, configVersion]);

  const pickPackage = (qty: number) => {
    setSelectedPackage(qty);
    setCustomQty("");
    const cached = peekQueryCache<Quote>(starsQuoteCacheKey(qty, configVersion)) ?? quoteByQty[qty];
    if (cached) applyLiveQuote(cached);
  };

  const onCustomQtyChange = (value: string) => {
    const next = applyIntegerInput(value);
    setCustomQty(next);
    if (next.trim()) setSelectedPackage(null);
    else setSelectedPackage(defaultPackageQty);
  };

  const clearStars = () => {
    setCustomQty("");
    setCommittedCustomQty("");
    setSelectedPackage(defaultPackageQty);
    const cached =
      peekQueryCache<Quote>(starsQuoteCacheKey(defaultPackageQty, configVersion)) ?? quoteByQty[defaultPackageQty];
    if (cached) applyLiveQuote(cached);
  };

  const qtyIssue =
    !customQtyPending && committedCustomQty.trim() && !quantityValid
      ? quantity < minQty
        ? t.amountTooLow
        : quantity > maxQty
          ? t.amountTooHigh
          : t.invalidAmount
      : selectedPackage == null && !customQty.trim()
        ? t.starsRequired
        : "";

  const canSubmit =
    !!stars &&
    recipient.valid &&
    !customQtyPending &&
    quantityValid &&
    // Sticky retail is enough to buy — don't disable CTA while a new package quote loads.
    retailUzsPerStar != null &&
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
          asset: "STARS",
          fiat_currency: "UZS",
          recipient: recipient.normalized,
          quantity,
          idempotency_key: newIdempotencyKey(),
        }),
      });
      noteLocalDomainMutation(["orders", "home"]);
      if (order.risk_review || order.meta_safe?.risk_review) {
        showRiskReviewToast(locale, "order", order.id);
      } else {
        showToast(t.orderCreated, "success", 3200, `order-created:${order.id}`, false);
      }
      router.push(`/orders/${order.id}/success`);
    } catch (err) {
      showApiErrorToast(err, locale);
    } finally {
      setSubmitting(false);
    }
  }, [
    canSubmit,
    locale,
    quantity,
    recipient.normalized,
    recipient.valid,
    router,
    t.orderCreated,
  ]);

  useBottomCta({
    label: t.buyCta,
    disabled: !canSubmit,
    loading: submitting,
    onClick: () => void onSubmit(),
  });

  const visiblePackages = useMemo(() => {
    if (packagesExpanded || packages.length <= PACKAGES_COLLAPSED) return packages;

    const byQty = new Map(packages.map((p) => [p.quantity, p]));
    const head = PACKAGES_COLLAPSED_QTY.map((qty) => byQty.get(qty)).filter(
      (p): p is StarsPackage => !!p,
    );
    // Fallback if curated qty missing from API — keep first N packages.
    const collapsed =
      head.length >= PACKAGES_COLLAPSED
        ? head.slice(0, PACKAGES_COLLAPSED)
        : [
            ...head,
            ...packages.filter((p) => !head.some((h) => h.quantity === p.quantity)),
          ].slice(0, PACKAGES_COLLAPSED);

    if (selectedPackage == null || collapsed.some((p) => p.quantity === selectedPackage)) {
      return collapsed;
    }
    const selected = byQty.get(selectedPackage);
    if (!selected) return collapsed;
    return [...collapsed.slice(0, PACKAGES_COLLAPSED - 1), selected];
  }, [packages, packagesExpanded, selectedPackage]);
  const canTogglePackages = packages.length > PACKAGES_COLLAPSED;

  if (!stars) {
    return <BuyFormSkeleton />;
  }

  return (
    <div className="flex flex-col gap-4">
      <div data-onboard="stars-recipient">
        <RecipientUsernameField
          ref={recipientRef}
          inputId="starpay-username"
          forceError={submitAttempted}
          onStateChange={setRecipient}
        />
      </div>

      {/* Custom stars */}
      <section data-onboard="stars-amount">
        <div className="mb-2 flex items-center justify-between gap-2">
          <label
            htmlFor="starpay-stars"
            className="text-[12.5px] font-semibold text-foreground"
          >
            {t.starsLabel}
          </label>
        </div>
        <div className="relative">
          <span className="pointer-events-none absolute left-5 top-1/2 flex h-[22px] w-[22px] -translate-y-1/2 items-center justify-center">
            <StarsMark className="h-[18px] w-[18px]" />
          </span>
          <input
            id="starpay-stars"
            inputMode="numeric"
            className={cn(
              "starpay-field h-12 w-full rounded-full border border-border bg-surface text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
              "pl-14",
              customQty.trim() || customPriceLabel || (customQty.trim() && !customQtyPending && quoteLoading)
                ? "pr-[9.5rem]"
                : "pr-3",
            )}
            value={customQty}
            placeholder={starsPlaceholder}
            onChange={(e) => onCustomQtyChange(e.target.value)}
          />
          <div className="absolute right-3.5 top-1/2 flex -translate-y-1/2 items-center gap-1.5">
            {customQty.trim() &&
            !customQtyPending &&
            !customPriceLabel &&
            quoteLoading ? (
              <Skeleton className="h-3.5 w-16 rounded-full" />
            ) : customPriceLabel ? (
              <>
                {customDiscountBadge ? (
                  <span
                    className={cn(
                      "shrink-0 rounded-full bg-red-600 px-2 py-0.5",
                      "text-[11px] font-semibold tabular-nums leading-none text-white",
                    )}
                  >
                    {customDiscountBadge}
                  </span>
                ) : null}
                <span className="max-w-[5.5rem] truncate text-right text-[12.5px] font-medium text-muted">
                  {customPriceLabel}
                </span>
              </>
            ) : null}
            {customQty.trim() ? (
              <button
                type="button"
                onClick={clearStars}
                aria-label={t.clearInput}
                className="flex h-7 w-7 items-center justify-center rounded-md text-muted hover:text-foreground"
              >
                <X size={18} weight="bold" aria-hidden />
              </button>
            ) : null}
          </div>
        </div>
        <p
          className={cn(
            "mt-2 min-h-4 text-[11.5px] leading-4",
            qtyIssue && committedCustomQty.trim() && !customQtyPending
              ? "text-destructive"
              : "invisible",
          )}
          aria-live="polite"
        >
          {(qtyIssue && committedCustomQty.trim() && !customQtyPending ? qtyIssue : "") ||
            "\u00a0"}
        </p>
      </section>

      {/* or divider */}
      <div className="flex items-center gap-3 px-1">
        <div className="h-px flex-1 bg-border" />
        <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">{t.orDivider}</span>
        <div className="h-px flex-1 bg-border" />
      </div>

      {/* Packages */}
      <section>
        <p className="mb-2 px-0.5 text-[12.5px] font-semibold text-foreground">{t.packagesLabel}</p>
        <div className="flex flex-col gap-2">
          {visiblePackages.map((pkg) => {
            const active = selectedPackage === pkg.quantity;
            const price = formatPackagePrice(pkg.quantity);
            const badge = packageDiscountBadge(pkg.quantity);
            return (
              <button
                key={pkg.quantity}
                type="button"
                onClick={() => pickPackage(pkg.quantity)}
                className={cn(
                  "flex h-12 w-full items-center gap-[18px] rounded-full px-5 text-left transition active:scale-[0.99]",
                  // Global `button { border: none }` is unlayered and beats Tailwind borders.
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
                  <StarsMark className="h-[18px] w-[18px]" />
                  <span
                    className={cn(
                      "min-w-0 text-[13px] font-semibold",
                      active ? "text-primary" : "text-foreground",
                    )}
                  >
                    {formatInteger(pkg.quantity)}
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

          {canTogglePackages ? (
            <button
              type="button"
              onClick={() => setPackagesExpanded((v) => !v)}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-full bg-surface text-xs font-semibold text-foreground transition hover:bg-surface-hover active:scale-[0.99]"
            >
              <span>{packagesExpanded ? t.hidePackages : t.showAllPackages}</span>
              {packagesExpanded ? (
                <CaretUp size={16} weight="bold" aria-hidden />
              ) : (
                <CaretDown size={16} weight="bold" aria-hidden />
              )}
            </button>
          ) : null}
        </div>
      </section>
    </div>
  );
}
