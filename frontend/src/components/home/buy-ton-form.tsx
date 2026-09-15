"use client";

import { ArrowsDownUp } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button } from "@/components/ui/button";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { BuyFormSkeleton, Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast, showRiskReviewToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatFiat } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { applyDecimalInput, applyIntegerInput, stripGrouping } from "@/lib/numbers";
import { peekQueryCache, writeQueryCache, isQueryCacheFresh } from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import {
  isValidTonAddress,
  newIdempotencyKey,
  type AmountMode,
  type Asset,
  type FiatCurrency,
  type Order,
  type Quote,
} from "@/lib/orders";

type StackOrder = "receive-first" | "pay-first";

const QUOTE_DEBOUNCE_MS = 400;
const RATE_SAMPLE_STALE_MS = 90_000;

function rateSampleCacheKey(symbol: string, fiat: string) {
  return `home:rate-sample:${symbol}:${fiat}`;
}

type RateSampleCache = { rate: number };

function parseAmount(display: string): string {
  return stripGrouping(display).trim();
}

function formatCryptoInput(value: string, decimals: number): string {
  return applyDecimalInput(value, Math.min(decimals, 9));
}

/** Format a computed crypto amount without trailing zeros (`0.1`, not `0.100000000`). */
function formatCryptoComputed(value: number, decimals: number): string {
  if (!Number.isFinite(value) || value <= 0) return "";
  const places = Math.min(decimals, 9);
  // Round out binary float dust (e.g. 2.000000038147 → 2).
  const factor = 10 ** places;
  const rounded = Math.round((value + Number.EPSILON) * factor) / factor;
  const fixed = rounded.toFixed(places);
  const trimmed = fixed.replace(/\.?0+$/, "");
  return formatCryptoInput(trimmed, decimals);
}

function formatFiatInput(value: string, currency: FiatCurrency): string {
  if (currency === "UZS") return applyIntegerInput(value);
  return applyDecimalInput(value, 2);
}

function formatFiatComputed(value: number, currency: FiatCurrency): string {
  if (!Number.isFinite(value) || value <= 0) return "";
  if (currency === "UZS") return formatFiatInput(String(Math.round(value)), currency);
  return formatFiatInput(value.toFixed(2), currency);
}

/** Optimistic sibling while waiting for server quote (same mid-rate as last quote). */
function cryptoToFiatDisplay(cryptoRaw: string, rate: number, currency: FiatCurrency): string {
  const crypto = Number(parseAmount(cryptoRaw));
  if (!Number.isFinite(crypto) || crypto <= 0 || !Number.isFinite(rate) || rate <= 0) return "";
  return formatFiatComputed(crypto * rate, currency);
}

function fiatToCryptoDisplay(fiatRaw: string, rate: number, decimals: number): string {
  const fiat = Number(parseAmount(fiatRaw));
  if (!Number.isFinite(fiat) || fiat <= 0 || !Number.isFinite(rate) || rate <= 0) return "";
  return formatCryptoComputed(fiat / rate, decimals);
}

type AmountBound = {
  crypto: number;
  fiat: number;
  cryptoDisplay: string;
  fiatDisplay: string;
};

function resolveEffectiveMins(
  cryptoMinRaw: number | null,
  fiatMinRaw: number | null,
  rate: number,
  decimals: number,
  currency: FiatCurrency,
): AmountBound | null {
  let minCrypto = 0;
  let minFiat = 0;

  if (cryptoMinRaw != null && Number.isFinite(cryptoMinRaw) && cryptoMinRaw > 0) {
    minCrypto = cryptoMinRaw;
  }
  if (fiatMinRaw != null && Number.isFinite(fiatMinRaw) && fiatMinRaw > 0) {
    minFiat = Math.ceil(fiatMinRaw);
  }

  if (minCrypto <= 0 && minFiat <= 0) return null;

  if (rate > 0) {
    // Only derive crypto from an independent fiat floor — never raise crypto from a
    // fiat that was itself ceil'd from crypto (that creates 2.000000038… dust).
    if (minCrypto <= 0 && minFiat > 0) {
      minCrypto = minFiat / rate;
    }
    if (minCrypto > 0) {
      minFiat = Math.max(minFiat, Math.ceil(minCrypto * rate - 1e-9));
    }
  }

  return {
    crypto: minCrypto,
    fiat: minFiat,
    cryptoDisplay: formatCryptoComputed(minCrypto, decimals) || "0",
    fiatDisplay: formatFiatInput(String(minFiat), currency) || "0",
  };
}

function resolveEffectiveMaxs(
  cryptoMaxRaw: number | null,
  fiatMaxRaw: number | null,
  rate: number,
  decimals: number,
  currency: FiatCurrency,
): AmountBound | null {
  let maxCrypto = Number.POSITIVE_INFINITY;
  let maxFiat = Number.POSITIVE_INFINITY;

  if (cryptoMaxRaw != null && Number.isFinite(cryptoMaxRaw) && cryptoMaxRaw > 0) {
    maxCrypto = cryptoMaxRaw;
  }
  if (fiatMaxRaw != null && Number.isFinite(fiatMaxRaw) && fiatMaxRaw > 0) {
    maxFiat = Math.floor(fiatMaxRaw);
  }

  if (!Number.isFinite(maxCrypto) && !Number.isFinite(maxFiat)) return null;

  if (rate > 0) {
    // Same rule as mins: don't round-trip floor(fiat)/rate back into crypto.
    if (!Number.isFinite(maxCrypto) && Number.isFinite(maxFiat)) {
      maxCrypto = maxFiat / rate;
    }
    if (Number.isFinite(maxCrypto)) {
      maxFiat = Math.min(maxFiat, Math.floor(maxCrypto * rate + 1e-9));
    }
  }

  return {
    crypto: maxCrypto,
    fiat: maxFiat,
    cryptoDisplay: formatCryptoComputed(maxCrypto, decimals) || "",
    fiatDisplay: formatFiatInput(String(maxFiat), currency) || "",
  };
}

function amountPlaceholder(
  minDisplay: string | null | undefined,
  maxDisplay: string | null | undefined,
): string | undefined {
  const hasMin = !!minDisplay;
  const hasMax = !!maxDisplay;
  if (hasMin && hasMax) return `${minDisplay} - ${maxDisplay}`;
  if (hasMin) return `${minDisplay} >`;
  if (hasMax) return `< ${maxDisplay}`;
  return undefined;
}

function FieldError({ message }: { message: string | null }) {
  return <p className="mt-3.5 h-[16px] px-1 text-xs text-destructive">{message}</p>;
}

function AmountField({
  fieldId,
  label,
  value,
  onChange,
  onBlur,
  suffix,
  placeholder,
  inputMode,
  error,
  loading = false,
}: {
  fieldId: "receive" | "pay";
  label: string;
  value: string;
  onChange: (value: string) => void;
  onBlur: () => void;
  suffix: ReactNode;
  placeholder?: string;
  inputMode: "decimal" | "numeric";
  error?: string | null;
  loading?: boolean;
}) {
  return (
    <div>
      <div
        className={cn(
          "rounded-[10px] bg-surface-hover p-4",
          "focus-within:[box-shadow:inset_0_0_0_1px_color-mix(in_srgb,var(--border)_55%,var(--primary))]",
          error &&
            "[box-shadow:inset_0_0_0_1px_color-mix(in_srgb,var(--destructive)_70%,transparent)]",
        )}
      >
        <p className="mb-3 text-xs font-medium tracking-wide text-muted-foreground">{label}</p>
        <div className="flex items-end gap-3">
          {loading ? (
            <Skeleton className="h-9 min-w-0 flex-1 rounded-[8px]" />
          ) : (
            <input
              id={`starpay-${fieldId}`}
              type="text"
              inputMode={inputMode}
              autoComplete="off"
              value={value}
              onChange={(event) => onChange(event.target.value)}
              onBlur={onBlur}
              placeholder={placeholder}
              aria-label={label}
              aria-invalid={!!error}
              className={cn(
                "min-w-0 flex-1 bg-transparent text-3xl font-semibold tabular-nums text-foreground",
                "placeholder:text-muted-foreground/60",
                "border-none outline-none focus-visible:outline-none",
              )}
            />
          )}
          <span className="inline-flex shrink-0 items-center rounded-full bg-surface-elevated px-2.5 py-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {suffix}
          </span>
        </div>
        <FieldError message={error ?? null} />
      </div>
    </div>
  );
}

/**
 * Dual-amount sync (premium-service ExchangePage pattern):
 * - Amounts stay keyed by asset (GRAM / UZS).
 * - Typed side is authority; only the sibling is rewritten from quote/rate.
 * - Swap flips UI order only — never re-quotes / round-trips.
 */
export function BuyTonForm({ assets }: { assets: Asset[] }) {
  const { locale } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];

  const ton = useMemo(
    () => assets.find((a) => a.symbol === "GRAM") || assets[0] || null,
    [assets],
  );
  const tonDecimals = ton?.decimals ?? 9;
  const assetSymbol = ton?.symbol || "GRAM";
  const fiatCurrency: FiatCurrency = "UZS";

  const cachedSample = ton
    ? peekQueryCache<RateSampleCache>(rateSampleCacheKey(ton.symbol, fiatCurrency))
    : undefined;
  const cachedRate = cachedSample && cachedSample.rate > 0 ? cachedSample.rate : null;

  /** Which asset the user last typed — never flipped by swap. */
  const [authority, setAuthority] = useState<AmountMode>("crypto");
  const [stackOrder, setStackOrder] = useState<StackOrder>("receive-first");
  const [cryptoValue, setCryptoValue] = useState("");
  const [fiatValue, setFiatValue] = useState("");
  const [destination, setDestination] = useState("");
  const [liveQuote, setLiveQuote] = useState<Quote | null>(null);
  /** Frozen 1 GRAM sample — drives the rate label (empty form) + min/max forever. */
  const [anchorRate, setAnchorRate] = useState<number | null>(cachedRate);
  /** Last effective rate for optimistic sibling convert (may follow live quotes). */
  const [convertRate, setConvertRate] = useState<number | null>(cachedRate);
  const [mins, setMins] = useState<AmountBound | null>(null);
  const [maxs, setMaxs] = useState<AmountBound | null>(null);
  const [rateExpiresAt, setRateExpiresAt] = useState<string | null>(null);
  const [rateLoading, setRateLoading] = useState(() => cachedRate == null);
  const [rateBootstrapped, setRateBootstrapped] = useState(() => cachedRate != null);
  const [submitting, setSubmitting] = useState(false);
  const [touched, setTouched] = useState({ receive: false, pay: false, address: false });
  const [submitAttempted, setSubmitAttempted] = useState(false);

  const quoteReqId = useRef(0);
  /** Blur-normalize of the authority field must not enqueue another quote. */
  const skipNextAuthorityQuote = useRef(false);
  const boundsFrozenRef = useRef(false);
  const authorityRef = useRef(authority);
  const cryptoValueRef = useRef(cryptoValue);
  const fiatValueRef = useRef(fiatValue);
  const convertRateRef = useRef(convertRate);
  const anchorRateRef = useRef(anchorRate);
  authorityRef.current = authority;
  cryptoValueRef.current = cryptoValue;
  fiatValueRef.current = fiatValue;
  convertRateRef.current = convertRate;
  anchorRateRef.current = anchorRate;

  const addressValid = isValidTonAddress(destination);

  const fiatMinRaw: number | null = null;
  const fiatMaxRaw: number | null = null;
  const cryptoMinRaw =
    ton?.min_buy_amount != null && Number(ton.min_buy_amount) > 0
      ? Number(ton.min_buy_amount)
      : null;
  const cryptoMaxRaw =
    ton?.max_buy_amount != null && Number(ton.max_buy_amount) > 0
      ? Number(ton.max_buy_amount)
      : null;

  /**
   * Empty-form rate sample targets 1 GRAM so the label "1 GRAM ≈ X" matches typing 1 GRAM.
   * (min_buy samples inflate X because gas is nearly fixed per swap.)
   */
  const sampleCrypto = useMemo(() => {
    if (cryptoMinRaw != null && cryptoMinRaw > 1) return String(cryptoMinRaw);
    if (cryptoMaxRaw != null && cryptoMaxRaw > 0 && cryptoMaxRaw < 1) return String(cryptoMaxRaw);
    return "1";
  }, [cryptoMaxRaw, cryptoMinRaw]);

  const freezeBoundsFromRate = useCallback(
    (rate: number) => {
      if (boundsFrozenRef.current || !(rate > 0)) return;
      boundsFrozenRef.current = true;
      setMins(resolveEffectiveMins(cryptoMinRaw, fiatMinRaw, rate, tonDecimals, fiatCurrency));
      setMaxs(resolveEffectiveMaxs(cryptoMaxRaw, fiatMaxRaw, rate, tonDecimals, fiatCurrency));
    },
    [cryptoMaxRaw, cryptoMinRaw, fiatCurrency, fiatMaxRaw, fiatMinRaw, tonDecimals],
  );

  /** Server quote may only rewrite the non-authority side. */
  const applyQuote = useCallback(
    (quote: Quote, mode: AmountMode) => {
      const crypto = Number(quote.amount_crypto);
      const fiat = Number(quote.amount_fiat);
      if (!Number.isFinite(crypto) || crypto <= 0 || !Number.isFinite(fiat) || fiat <= 0) {
        setLiveQuote(null);
        setRateExpiresAt(null);
        return;
      }
      const effective = fiat / crypto;
      setLiveQuote(quote);
      setConvertRate(effective);
      setRateExpiresAt(quote.expires_at);
      // Sibling-only write: debounce effect watches authority field, so this won't re-quote.
      if (mode === "crypto") {
        setFiatValue(formatFiatComputed(fiat, fiatCurrency));
      } else {
        setCryptoValue(formatCryptoComputed(crypto, tonDecimals));
      }
    },
    [fiatCurrency, tonDecimals],
  );

  const refreshQuote = useCallback(
    async (opts?: { forceSample?: boolean; refreshCached?: boolean }) => {
      if (!ton) {
        setLiveQuote(null);
        setRateLoading(false);
        setRateBootstrapped(true);
        return;
      }

      const mode = authorityRef.current;
      const cryptoRaw = parseAmount(cryptoValueRef.current);
      const fiatRaw = parseAmount(fiatValueRef.current);
      const hasPrimary =
        mode === "crypto" ? !!cryptoRaw && Number(cryptoRaw) > 0 : !!fiatRaw && Number(fiatRaw) > 0;

      // Bootstrap/sample must never overwrite a live amount quote.
      if (opts?.forceSample && hasPrimary) {
        setRateBootstrapped(true);
        return;
      }
      // Already have a frozen empty-form rate — don't re-sample (avoids 36k→19k flicker),
      // unless remount soft-refresh explicitly asked for it.
      if (opts?.forceSample && !hasPrimary && anchorRateRef.current != null && !opts.refreshCached) {
        setRateBootstrapped(true);
        setRateLoading(false);
        return;
      }

      const useSample = opts?.forceSample || !hasPrimary;
      const reqId = ++quoteReqId.current;
      setRateLoading(true);
      try {
        const body: Record<string, string> = {
          asset: ton.symbol,
          fiat_currency: fiatCurrency,
        };
        if (useSample) {
          body.amount_crypto = sampleCrypto;
        } else if (mode === "crypto") {
          body.amount_crypto = cryptoRaw;
        } else {
          body.amount_fiat = fiatRaw;
        }

        const quote = await apiFetch<Quote>("/orders/quote", {
          method: "POST",
          body: JSON.stringify(body),
        });
        if (reqId !== quoteReqId.current) return;

        // Re-check inputs — never apply a stale response after clear / authority flip.
        const stillPrimary =
          authorityRef.current === "crypto"
            ? !!parseAmount(cryptoValueRef.current) &&
              Number(parseAmount(cryptoValueRef.current)) > 0
            : !!parseAmount(fiatValueRef.current) &&
              Number(parseAmount(fiatValueRef.current)) > 0;
        if (useSample && stillPrimary) {
          return;
        }
        if (!useSample && (!stillPrimary || authorityRef.current !== mode)) {
          return;
        }

        if (useSample) {
          const crypto = Number(quote.amount_crypto);
          const fiat = Number(quote.amount_fiat);
          if (Number.isFinite(crypto) && crypto > 0 && Number.isFinite(fiat) && fiat > 0) {
            const rate = fiat / crypto;
            setLiveQuote(null);
            convertRateRef.current = rate;
            setConvertRate(rate);
            // Anchor + bounds: set once for the session.
            if (anchorRateRef.current == null) {
              anchorRateRef.current = rate;
              setAnchorRate(rate);
              freezeBoundsFromRate(rate);
            } else {
              // Silent re-sample after remount — refresh displayed rate without bouncing UI.
              anchorRateRef.current = rate;
              setAnchorRate(rate);
            }
            writeQueryCache(rateSampleCacheKey(ton.symbol, fiatCurrency), { rate } satisfies RateSampleCache);
            setRateExpiresAt(quote.expires_at);
          }
        } else {
          applyQuote(quote, mode);
        }
      } catch (error) {
        if (reqId !== quoteReqId.current) return;
        if (!useSample) {
          setLiveQuote(null);
          setRateExpiresAt(null);
        }
        showApiErrorToast(error, locale);
      } finally {
        // Always clear the bootstrap skeleton; only the latest request owns rateLoading.
        setRateBootstrapped(true);
        if (reqId === quoteReqId.current) {
          setRateLoading(false);
        }
      }
    },
    [applyQuote, fiatCurrency, freezeBoundsFromRate, locale, sampleCrypto, ton],
  );

  // Bootstrap sample once per asset/currency — hydrate from cache so Home remounts skip skeleton.
  const tonSymbol = ton?.symbol ?? null;
  useEffect(() => {
    if (!tonSymbol) return;

    const cacheKey = rateSampleCacheKey(tonSymbol, fiatCurrency);
    const cached = peekQueryCache<RateSampleCache>(cacheKey);

    setLiveQuote(null);
    setRateExpiresAt(null);

    if (cached && cached.rate > 0) {
      boundsFrozenRef.current = false;
      anchorRateRef.current = cached.rate;
      convertRateRef.current = cached.rate;
      setAnchorRate(cached.rate);
      setConvertRate(cached.rate);
      freezeBoundsFromRate(cached.rate);
      setRateBootstrapped(true);
      setRateLoading(false);
      if (!isQueryCacheFresh(cacheKey, RATE_SAMPLE_STALE_MS)) {
        void refreshQuote({ forceSample: true, refreshCached: true });
      }
      return;
    }

    boundsFrozenRef.current = false;
    anchorRateRef.current = null;
    convertRateRef.current = null;
    setAnchorRate(null);
    setConvertRate(null);
    setMins(null);
    setMaxs(null);
    setRateBootstrapped(false);
    setRateLoading(true);
    void refreshQuote({ forceSample: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tonSymbol, fiatCurrency]);

  // Debounce quote from the authority field only (premium: typed side is source of truth).
  // Empty fields must NOT bump quoteReqId — that was cancelling the bootstrap sample and
  // leaving the home page on BuyFormSkeleton forever.
  useEffect(() => {
    if (skipNextAuthorityQuote.current) {
      skipNextAuthorityQuote.current = false;
      return;
    }
    const primary =
      authority === "crypto" ? parseAmount(cryptoValue) : parseAmount(fiatValue);
    if (!primary || Number(primary) <= 0) {
      setLiveQuote(null);
      return;
    }
    const id = window.setTimeout(() => {
      void refreshQuote();
    }, QUOTE_DEBOUNCE_MS);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authority, authority === "crypto" ? cryptoValue : fiatValue, refreshQuote]);

  // TTL: refresh derived amount quote only (never re-bootstrap / never move mins-maxs).
  useEffect(() => {
    if (!rateExpiresAt) return;
    const refreshAt = new Date(rateExpiresAt).getTime() - 1_000;
    const delay = Math.max(0, refreshAt - Date.now());
    const id = window.setTimeout(() => {
      const mode = authorityRef.current;
      const primary =
        mode === "crypto"
          ? parseAmount(cryptoValueRef.current)
          : parseAmount(fiatValueRef.current);
      if (!primary || Number(primary) <= 0) return;
      void refreshQuote();
    }, delay);
    return () => window.clearTimeout(id);
  }, [rateExpiresAt, refreshQuote]);

  const handleReceiveChange = (raw: string) => {
    const next = formatCryptoInput(raw, tonDecimals);
    setAuthority("crypto");
    setCryptoValue(next);
    const rate = convertRateRef.current ?? anchorRateRef.current;
    if (!parseAmount(next)) {
      setFiatValue("");
      setLiveQuote(null);
      return;
    }
    if (rate != null && rate > 0) {
      setFiatValue(cryptoToFiatDisplay(next, rate, fiatCurrency));
    }
  };

  const handlePayChange = (raw: string) => {
    const next = formatFiatInput(raw, fiatCurrency);
    setAuthority("fiat");
    setFiatValue(next);
    const rate = convertRateRef.current ?? anchorRateRef.current;
    if (!parseAmount(next)) {
      setCryptoValue("");
      setLiveQuote(null);
      return;
    }
    if (rate != null && rate > 0) {
      setCryptoValue(fiatToCryptoDisplay(next, rate, tonDecimals));
    }
  };

  /** Premium swapPairAmounts: flip layout only — keep asset amounts & authority. */
  const handleSwap = () => {
    setStackOrder((order) => (order === "receive-first" ? "pay-first" : "receive-first"));
  };

  const normalizeOnBlur = (side: "crypto" | "fiat") => {
    if (side === "crypto") {
      setTouched((prev) => ({ ...prev, receive: true }));
      if (authority !== "crypto" || !liveQuote) return;
      const canonical = formatCryptoComputed(Number(liveQuote.amount_crypto), tonDecimals);
      if (canonical && parseAmount(cryptoValue) === parseAmount(canonical) && cryptoValue !== canonical) {
        skipNextAuthorityQuote.current = true;
        setCryptoValue(canonical);
      }
      return;
    }
    setTouched((prev) => ({ ...prev, pay: true }));
    if (authority !== "fiat" || !liveQuote) return;
    const canonical = formatFiatComputed(Number(liveQuote.amount_fiat), fiatCurrency);
    if (
      canonical &&
      Math.abs(Number(parseAmount(fiatValue)) - Number(liveQuote.amount_fiat)) < 0.5 &&
      fiatValue !== canonical
    ) {
      skipNextAuthorityQuote.current = true;
      setFiatValue(canonical);
    }
  };

  const cryptoIssue = useMemo(() => {
    const raw = parseAmount(cryptoValue);
    if (!raw) return null;
    if (Number(raw) <= 0) return t.invalidAmount;
    // Epsilon: avoid float noise rejecting an amount equal to the displayed min.
    if (mins && Number(raw) + 1e-9 < mins.crypto) return t.amountTooLow;
    if (maxs && Number(raw) - 1e-9 > maxs.crypto) return t.amountTooHigh;
    return null;
  }, [cryptoValue, maxs, mins, t.amountTooHigh, t.amountTooLow, t.invalidAmount]);

  const fiatIssue = useMemo(() => {
    const raw = parseAmount(fiatValue);
    if (!raw) return null;
    if (Number(raw) <= 0) return t.invalidAmount;
    if (mins && Number(raw) < mins.fiat) return t.amountTooLow;
    if (maxs && Number(raw) > maxs.fiat) return t.amountTooHigh;
    return null;
  }, [fiatValue, maxs, mins, t.amountTooHigh, t.amountTooLow, t.invalidAmount]);

  const addressIssue = useMemo(() => {
    if (!destination.trim()) return null;
    if (!isValidTonAddress(destination)) return t.invalidAddress;
    return null;
  }, [destination, t.invalidAddress]);

  const cryptoError = touched.receive || submitAttempted ? cryptoIssue : null;
  const fiatError = touched.pay || submitAttempted ? fiatIssue : null;
  const addressError = addressIssue;

  const amountValid =
    !!parseAmount(cryptoValue) &&
    Number(parseAmount(cryptoValue)) > 0 &&
    !!parseAmount(fiatValue) &&
    Number(parseAmount(fiatValue)) > 0;

  const quoteMatchesInput = useMemo(() => {
    if (!liveQuote) return false;
    if (authority === "crypto") {
      return Math.abs(Number(liveQuote.amount_crypto) - Number(parseAmount(cryptoValue))) < 1e-9;
    }
    return Math.abs(Number(liveQuote.amount_fiat) - Number(parseAmount(fiatValue))) < 0.5;
  }, [authority, cryptoValue, fiatValue, liveQuote]);

  /**
   * Empty form: frozen 1 GRAM anchor (stable).
   * Typed amount with matching quote: effective rate of that quote (matches inputs).
   */
  const displayRate = useMemo(() => {
    if (liveQuote && quoteMatchesInput) {
      const crypto = Number(liveQuote.amount_crypto);
      const fiat = Number(liveQuote.amount_fiat);
      if (Number.isFinite(crypto) && crypto > 0 && Number.isFinite(fiat) && fiat > 0) {
        return fiat / crypto;
      }
    }
    return anchorRate;
  }, [anchorRate, liveQuote, quoteMatchesInput]);

  const canSubmit =
    !!ton &&
    amountValid &&
    addressValid &&
    liveQuote != null &&
    quoteMatchesInput &&
    !rateLoading &&
    !submitting &&
    !cryptoIssue &&
    !fiatIssue;

  const onBuy = async () => {
    setSubmitAttempted(true);
    setTouched({ receive: true, pay: true, address: true });

    if (!ton || !liveQuote) return;
    if (!addressValid || addressIssue || cryptoIssue || fiatIssue || !amountValid) return;

    setSubmitting(true);
    try {
      const expired = rateExpiresAt && new Date(rateExpiresAt).getTime() <= Date.now();
      if (expired || !quoteMatchesInput) {
        await refreshQuote();
      }

      const orderBody: Record<string, string> = {
        asset: ton.symbol,
        fiat_currency: fiatCurrency,
        destination_address: destination.trim(),
        idempotency_key: newIdempotencyKey(),
      };
      // Submit only the authoritative side (premium / server re-quotes the rest).
      if (authority === "crypto") orderBody.amount_crypto = parseAmount(cryptoValue);
      else orderBody.amount_fiat = parseAmount(fiatValue);

      noteLocalDomainMutation(["orders", "home"]);
      const order = await apiFetch<Order>("/orders", {
        method: "POST",
        body: JSON.stringify(orderBody),
      });

      if (order.risk_review || order.meta_safe?.risk_review) {
        showRiskReviewToast(locale, "order", order.id);
      } else {
        showToast(t.orderCreated, "success", 3200, `order-created:${order.id}`, false);
      }
      router.push(`/orders/${order.id}/success`);
    } catch (error) {
      showApiErrorToast(error, locale);
      setSubmitting(false);
    }
  };

  // Skeleton only while the first sample is in flight — never block the form forever.
  const awaitingRate = !rateBootstrapped && anchorRate == null && rateLoading;

  if (awaitingRate) {
    return <BuyFormSkeleton />;
  }

  const receiveField = (
    <AmountField
      fieldId="receive"
      label={t.youReceive}
      value={cryptoValue}
      onChange={handleReceiveChange}
      onBlur={() => normalizeOnBlur("crypto")}
      suffix={assetSymbol}
      placeholder={amountPlaceholder(mins?.cryptoDisplay, maxs?.cryptoDisplay)}
      inputMode="decimal"
      error={cryptoError}
      loading={rateLoading && anchorRate == null}
    />
  );

  const payField = (
    <AmountField
      fieldId="pay"
      label={t.youPay}
      value={fiatValue}
      onChange={handlePayChange}
      onBlur={() => normalizeOnBlur("fiat")}
      suffix={fiatCurrency}
      placeholder={amountPlaceholder(mins?.fiatDisplay, maxs?.fiatDisplay)}
      inputMode="numeric"
      error={fiatError}
      loading={rateLoading && anchorRate == null}
    />
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="relative flex flex-col gap-3">
        {stackOrder === "receive-first" ? (
          <>
            {receiveField}
            {payField}
          </>
        ) : (
          <>
            {payField}
            {receiveField}
          </>
        )}

        <div className="pointer-events-none absolute inset-x-0 top-1/2 z-10 flex -translate-y-1/2 justify-center">
          <button
            type="button"
            onClick={handleSwap}
            aria-label={t.swapAmountAria}
            className={cn(
              "pointer-events-auto flex h-12 w-12 items-center justify-center rounded-full",
              "border border-surface bg-background text-muted-foreground",
              "hover:bg-surface-hover hover:text-foreground",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
          >
            <ArrowsDownUp size={22} weight="bold" aria-hidden />
          </button>
        </div>
      </div>

      <div className="flex items-center justify-between gap-4 text-xs sm:text-sm">
        <span className="shrink-0 text-muted-foreground underline decoration-dotted underline-offset-4 text-xs">
          {t.rateLabel}
        </span>
        <span className="min-w-0 truncate text-right tabular-nums text-foreground text-[13px]">
          {displayRate != null ? (
            stackOrder === "receive-first" ? (
              `1 ${assetSymbol} ≈ ${formatFiat(String(Math.round(displayRate)), fiatCurrency)} ${fiatCurrency}`
            ) : (
              `1 ${fiatCurrency} ≈ ${formatCryptoComputed(1 / displayRate, tonDecimals)} ${assetSymbol}`
            )
          ) : rateLoading ? (
            <Skeleton className="ml-auto inline-block h-3.5 w-36 rounded-full align-middle" />
          ) : (
            "—"
          )}
        </span>
      </div>

      <div className="mt-4">
        <div className="relative">
          <input
            id="starpay-wallet"
            autoComplete="off"
            spellCheck={false}
            value={destination}
            onChange={(e) => setDestination(e.target.value.trim())}
            onBlur={() => setTouched((prev) => ({ ...prev, address: true }))}
            placeholder=" "
            aria-label={t.walletAddress}
            aria-invalid={!!addressError}
            className={cn(
              "peer starpay-field h-14 w-full rounded-full px-4 pt-5 pb-1.5 font-mono text-sm",
              "outline-none focus-visible:ring-2 focus-visible:ring-ring",
              addressError && "ring-2 ring-destructive/70",
            )}
          />
          <label
            htmlFor="starpay-wallet"
            className={cn(
              "pointer-events-none absolute left-4 z-10 origin-left text-muted-foreground transition-all duration-150",
              "top-1/2 -translate-y-1/2 text-xs",
              "peer-focus:top-2.5 peer-focus:-translate-y-1/3 peer-focus:text-[0.635rem]",
              "peer-[:not(:placeholder-shown)]:top-2.5 peer-[:not(:placeholder-shown)]:translate-y-0 peer-[:not(:placeholder-shown)]:text-[0.6875rem]",
            )}
          >
            {t.walletAddress}
          </label>
        </div>
        <FieldError message={addressError} />
      </div>

      <Button
        className="w-full"
        disabled={!canSubmit}
        loading={submitting}
        onClick={() => void onBuy()}
      >
        {t.buyCta}
      </Button>
    </div>
  );
}
