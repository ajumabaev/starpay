"use client";

import { Calculator } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";

import { StarIcon } from "@/components/icons/star-icon";
import { DiscountBadge } from "@/components/ui/discount-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { formatFiatWithShortLabel } from "@/lib/currency-labels";
import type { Locale } from "@/lib/i18n";
import {
  fetchLandingStarsQuoteCached,
  isLandingStarsQuoteFresh,
  landingStarsVolumeBadge,
  peekLandingStarsQuote,
  seedLandingStarsQuoteCache,
  type LandingStarsPriceRow,
} from "@/lib/landing-stars-pricing";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";
import type { VolumeDiscountTier } from "@/lib/orders";

const QUOTE_DEBOUNCE_MS = 400;
const DEFAULT_MIN = 50;
const DEFAULT_MAX = 3_000;

export function LandingStarsCalculator({
  locale,
  title,
  inputAria,
  volumeTiers,
  configVersion,
  seedRows,
  retailUzsPerStar,
  minQuantity = DEFAULT_MIN,
  maxQuantity = DEFAULT_MAX,
  value,
  onValueChange,
}: {
  locale: Locale;
  title: string;
  inputAria: string;
  volumeTiers?: VolumeDiscountTier;
  configVersion?: number;
  seedRows: LandingStarsPriceRow[];
  /** Retail UZS per Star — inline price before quote lands. */
  retailUzsPerStar?: number | null;
  minQuantity?: number;
  maxQuantity?: number;
  value: string;
  onValueChange: (next: string) => void;
}) {
  const [committedQty, setCommittedQty] = useState("");
  const [quoteByQty, setQuoteByQty] = useState<Partial<Record<number, LandingStarsPriceRow>>>({});
  const [quoteLoading, setQuoteLoading] = useState(false);
  const quoteSeq = useRef(0);

  useEffect(() => {
    seedLandingStarsQuoteCache(seedRows, configVersion);
    const map: Partial<Record<number, LandingStarsPriceRow>> = {};
    for (const row of seedRows) {
      map[row.quantity] = row;
    }
    setQuoteByQty((prev) => ({ ...map, ...prev }));
  }, [seedRows, configVersion]);

  useEffect(() => {
    if (!value.trim()) {
      setCommittedQty("");
      return;
    }
    const timer = window.setTimeout(() => {
      setCommittedQty(value);
    }, QUOTE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [value]);

  const qtyPending = stripGrouping(value).trim() !== stripGrouping(committedQty).trim();

  const quantity = useMemo(() => {
    const n = Number(stripGrouping(committedQty).trim());
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }, [committedQty]);

  const quantityValid = quantity >= minQuantity && quantity <= maxQuantity;

  const matchingQuote =
    (quantityValid ? quoteByQty[quantity] : null) ??
    (quantityValid ? peekLandingStarsQuote(quantity, configVersion) : null);

  const applyRow = useCallback((row: LandingStarsPriceRow) => {
    const qty = row.quantity;
    if (qty > 0) {
      setQuoteByQty((prev) => ({ ...prev, [qty]: row }));
    }
  }, []);

  useEffect(() => {
    if (!quantityValid) {
      setQuoteLoading(false);
      return;
    }
    const cached = peekLandingStarsQuote(quantity, configVersion) ?? quoteByQty[quantity];
    if (cached) applyRow(cached);
    if (cached && isLandingStarsQuoteFresh(quantity, configVersion)) {
      setQuoteLoading(false);
      return;
    }

    const seq = ++quoteSeq.current;
    if (!cached) setQuoteLoading(true);

    void fetchLandingStarsQuoteCached(quantity, configVersion)
      .then((row) => {
        if (seq !== quoteSeq.current) return;
        applyRow(row);
      })
      .catch(() => undefined)
      .finally(() => {
        if (seq === quoteSeq.current) setQuoteLoading(false);
      });
    // quoteByQty intentionally omitted — seed only, not re-run on map writes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quantity, quantityValid, applyRow, configVersion]);

  const badge = useMemo(() => {
    if (qtyPending || !committedQty.trim() || !quantityValid) return "";
    return landingStarsVolumeBadge(quantity, volumeTiers);
  }, [qtyPending, committedQty, quantityValid, quantity, volumeTiers]);

  const retailLabel = useMemo(() => {
    if (qtyPending || !committedQty.trim() || !quantityValid) return "";
    const before = Number(matchingQuote?.amount_fiat_before_discount);
    if (Number.isFinite(before) && before > 0) {
      return formatFiatWithShortLabel(locale, Math.round(before), "UZS");
    }
    const sale = Number(matchingQuote?.amount_fiat);
    const pct = Number(matchingQuote?.volume_discount_percent);
    if (Number.isFinite(sale) && Number.isFinite(pct) && pct > 0 && pct < 100) {
      const retail = sale / (1 - pct / 100);
      if (Number.isFinite(retail) && retail > sale) {
        return formatFiatWithShortLabel(locale, Math.round(retail), "UZS");
      }
    }
    const perStar = Number(retailUzsPerStar);
    if (Number.isFinite(perStar) && perStar > 0 && quantity > 0) {
      return formatFiatWithShortLabel(locale, Math.round(perStar * quantity), "UZS");
    }
    return "";
  }, [qtyPending, committedQty, quantityValid, matchingQuote, locale, retailUzsPerStar, quantity]);

  const saleLabel = useMemo(() => {
    if (qtyPending || !committedQty.trim() || !quantityValid) return "";
    const sale = Number(matchingQuote?.amount_fiat);
    if (Number.isFinite(sale) && sale > 0) {
      return formatFiatWithShortLabel(locale, Math.round(sale), "UZS");
    }
    return "";
  }, [qtyPending, committedQty, quantityValid, matchingQuote, locale]);

  const showInlineChrome =
    Boolean(value.trim()) &&
    !qtyPending &&
    quantityValid &&
    Boolean(retailLabel || badge || quoteLoading);

  const clampAndFormat = () => {
    const raw = stripGrouping(value).trim();
    if (!raw) return;
    const n = Math.floor(Number(raw));
    if (!Number.isFinite(n) || n <= 0) return;
    const clamped = Math.min(maxQuantity, Math.max(minQuantity, n));
    const formatted = formatInteger(clamped);
    if (formatted !== value) onValueChange(formatted);
  };

  const chromePad = showInlineChrome
    ? badge && retailLabel
      ? "pr-[11.5rem]"
      : badge || retailLabel
        ? "pr-[9.5rem]"
        : "pr-[8.5rem]"
    : "pr-4";

  const onInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    onValueChange(applyIntegerInput(e.target.value));
  };

  return (
    <aside className="rounded-2xl bg-surface p-5 sm:p-6">
      <div className="mb-4 flex items-center gap-3">
        <span
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
          aria-hidden
        >
          <Calculator size={24} weight="fill" />
        </span>
        <h3 className="text-base font-semibold text-foreground">{title}</h3>
      </div>

      <div className="relative">
        <span className="pointer-events-none absolute left-4 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center">
          <StarIcon className="h-5 w-5 text-primary" color="currentColor" />
        </span>
        <input
          type="text"
          inputMode="numeric"
          value={value}
          onChange={onInputChange}
          onBlur={clampAndFormat}
          placeholder={`${formatInteger(minQuantity)} – ${formatInteger(maxQuantity)}`}
          className={cn(
            "flex h-11 w-full items-center rounded-full bg-surface-elevated pl-11 text-sm font-medium text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring",
            chromePad,
          )}
          aria-label={inputAria}
        />
        {showInlineChrome ? (
          <div className="pointer-events-none absolute right-3.5 top-1/2 flex max-w-[10.5rem] -translate-y-1/2 items-center justify-end gap-1.5">
            {quoteLoading && !retailLabel && !badge ? (
              <Skeleton className="h-3.5 w-16 rounded-full" />
            ) : (
              <>
                {badge ? <DiscountBadge label={badge} /> : null}
                {retailLabel ? (
                  <span className="max-w-[5.5rem] truncate text-right text-[12.5px] font-medium tabular-nums text-muted-foreground line-through">
                    {retailLabel}
                  </span>
                ) : quoteLoading ? (
                  <Skeleton className="h-3.5 w-14 rounded-full" />
                ) : null}
              </>
            )}
          </div>
        ) : null}
      </div>
      <p
        className={cn(
          "mt-2 min-h-5 text-sm font-semibold tabular-nums lg:mt-3 lg:min-h-8 lg:text-2xl",
          saleLabel && !qtyPending ? "text-primary" : "invisible",
        )}
        aria-live="polite"
      >
        {saleLabel && !qtyPending ? saleLabel : "\u00a0"}
      </p>
    </aside>
  );
}