"use client";

import { CaretDown, CaretUp, MagnifyingGlass, User, X } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarPayLogo } from "@/components/icons/starpay-logo";
import { Button } from "@/components/ui/button";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { BuyFormSkeleton, Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { noteLocalDomainMutation } from "@/lib/domain-sync";
import { formatFiat } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { applyIntegerInput } from "@/lib/numbers";
import {
  fetchQueryCache,
  isQueryCacheFresh,
  peekQueryCache,
} from "@/lib/query-cache";
import { showToast } from "@/lib/toast-store";
import {
  isValidTelegramUsername,
  newIdempotencyKey,
  normalizeTelegramUsername,
  type Asset,
  type Order,
  type Quote,
  type StarsPackage,
} from "@/lib/orders";

const QUOTE_DEBOUNCE_MS = 400;
const QUOTE_STALE_MS = 60_000;
const VALIDATE_STALE_MS = 5 * 60_000;
const PACKAGES_COLLAPSED = 3;

type RecipientState = "idle" | "checking" | "valid" | "invalid" | "missing_self";

type RecipientInfo = {
  username: string;
  firstName: string;
  lastName: string;
  photoUrl: string | null;
};

type ValidateApiResult = {
  ok: boolean;
  username: string;
  name?: string;
  photo_url?: string | null;
};

function recipientCacheKey(handle: string) {
  return `recipients:validate:v2:${handle}`;
}

function quoteCacheKey(quantity: number) {
  return `orders:quote:STARS:UZS:${quantity}`;
}

function formatPersonName(firstName: string, lastName: string, fallback = ""): string {
  return `${firstName.trim()} ${lastName.trim()}`.trim() || fallback;
}

function splitPersonName(fullName: string): { firstName: string; lastName: string } {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return { firstName: "", lastName: "" };
  return { firstName: parts[0], lastName: parts.slice(1).join(" ") };
}

function selfTelegramPhoto(): string | null {
  if (typeof window === "undefined") return null;
  return (
    (
      window as Window & {
        Telegram?: { WebApp?: { initDataUnsafe?: { user?: { photo_url?: string } } } };
      }
    ).Telegram?.WebApp?.initDataUnsafe?.user?.photo_url || null
  );
}

function selfTelegramUsername(): string {
  if (typeof window === "undefined") return "";
  return normalizeTelegramUsername(
    (
      window as Window & {
        Telegram?: { WebApp?: { initDataUnsafe?: { user?: { username?: string } } } };
      }
    ).Telegram?.WebApp?.initDataUnsafe?.user?.username || "",
  );
}

function selfTelegramNames(): { firstName: string; lastName: string } {
  if (typeof window === "undefined") return { firstName: "", lastName: "" };
  const tg = (
    window as Window & {
      Telegram?: {
        WebApp?: { initDataUnsafe?: { user?: { first_name?: string; last_name?: string } } };
      };
    }
  ).Telegram?.WebApp?.initDataUnsafe?.user;
  return {
    firstName: (tg?.first_name || "").trim(),
    lastName: (tg?.last_name || "").trim(),
  };
}

export function BuyStarsForm({
  assets,
  packages,
}: {
  assets: Asset[];
  packages: StarsPackage[];
}) {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();

  const stars = useMemo(
    () => assets.find((a) => a.symbol === "STARS") || assets[0] || null,
    [assets],
  );

  const minQty = Math.max(50, Number(stars?.min_buy_amount || 50));
  const maxQty = Math.max(minQty, Number(stars?.max_buy_amount || 3000));

  const defaultPackageQty = useMemo(() => {
    const def = packages.find((p) => p.is_default) || packages[0];
    return def?.quantity ?? minQty;
  }, [packages, minQty]);

  const [username, setUsername] = useState("");
  const [recipientState, setRecipientState] = useState<RecipientState>("idle");
  const [recipientInfo, setRecipientInfo] = useState<RecipientInfo | null>(null);
  const [customQty, setCustomQty] = useState("");
  const [selectedPackage, setSelectedPackage] = useState<number | null>(defaultPackageQty);
  const [packagesExpanded, setPackagesExpanded] = useState(false);
  const [liveQuote, setLiveQuote] = useState<Quote | null>(null);
  const [quoteLoading, setQuoteLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitAttempted, setSubmitAttempted] = useState(false);

  const validateSeq = useRef(0);
  const quoteSeq = useRef(0);
  const lastValidatedHandle = useRef("");
  const recipientStateRef = useRef<RecipientState>("idle");
  const recipientInfoRef = useRef<RecipientInfo | null>(null);
  recipientStateRef.current = recipientState;
  recipientInfoRef.current = recipientInfo;

  useEffect(() => {
    setSelectedPackage(defaultPackageQty);
    setCustomQty("");
  }, [defaultPackageQty]);

  const quantity = useMemo(() => {
    if (selectedPackage != null) return selectedPackage;
    const n = Number(customQty.replace(/,/g, "").trim());
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }, [selectedPackage, customQty]);

  const quantityValid = quantity >= minQty && quantity <= maxQty;
  const usernameNormalized = normalizeTelegramUsername(username);
  const usernameFormatOk = isValidTelegramUsername(usernameNormalized);
  const recipientOk = recipientState === "valid" && usernameFormatOk;

  const uzsPerStar = useMemo(() => {
    if (!liveQuote || !quantityValid) return null;
    const fiat = Number(liveQuote.amount_fiat);
    const qty = Number(liveQuote.quantity || liveQuote.amount_crypto || quantity);
    if (!Number.isFinite(fiat) || !Number.isFinite(qty) || qty <= 0) return null;
    return fiat / qty;
  }, [liveQuote, quantityValid, quantity]);

  const formatPackagePrice = useCallback(
    (qty: number) => {
      if (uzsPerStar == null) return null;
      return `${formatFiat(uzsPerStar * qty, "UZS")} UZS`;
    },
    [uzsPerStar],
  );

  const pricesLoading = uzsPerStar == null;

  const starsPlaceholder = t.starsPlaceholder
    .replace("{min}", formatFiat(minQty, "UZS"))
    .replace("{max}", formatFiat(maxQty, "UZS"));

  const customPriceLabel = useMemo(() => {
    if (!customQty.trim()) return "";
    if (!quantityValid) return "";
    if (liveQuote && Number(liveQuote.quantity || liveQuote.amount_crypto) === quantity) {
      return `${formatFiat(liveQuote.amount_fiat, "UZS")} UZS`;
    }
    if (uzsPerStar != null) return `${formatFiat(uzsPerStar * quantity, "UZS")} UZS`;
    return "";
  }, [customQty, quantityValid, liveQuote, quantity, uzsPerStar]);

  const applyValidateResult = useCallback(
    (res: ValidateApiResult, requestedHandle: string) => {
      const confirmed = normalizeTelegramUsername(res.username || requestedHandle);
      const selfHandle =
        normalizeTelegramUsername(user?.telegram_username || "") || selfTelegramUsername();
      const isSelf = !!selfHandle && confirmed === selfHandle;
      const fromApi = splitPersonName(res.name || "");
      // Self → current Telegram user profile; others → Fragment/API name only.
      let firstName = "";
      let lastName = "";
      let photoUrl: string | null = res.photo_url || null;
      if (isSelf) {
        const fromTg = selfTelegramNames();
        firstName = fromTg.firstName || user?.telegram_first_name || fromApi.firstName;
        lastName = fromTg.lastName || user?.telegram_last_name || fromApi.lastName;
        photoUrl = selfTelegramPhoto() || photoUrl;
      } else {
        firstName = fromApi.firstName;
        lastName = fromApi.lastName;
      }
      setUsername(confirmed);
      setRecipientInfo({
        username: confirmed,
        firstName: firstName.trim(),
        lastName: lastName.trim(),
        photoUrl,
      });
      lastValidatedHandle.current = confirmed;
      setRecipientState("valid");
    },
    [user?.telegram_username, user?.telegram_first_name, user?.telegram_last_name],
  );

  const validateRecipient = useCallback(
    async (raw: string) => {
      const handle = normalizeTelegramUsername(raw);
      if (!handle) {
        setRecipientState("idle");
        setRecipientInfo(null);
        lastValidatedHandle.current = "";
        return;
      }
      if (!isValidTelegramUsername(handle)) {
        setRecipientState("invalid");
        setRecipientInfo(null);
        lastValidatedHandle.current = "";
        return;
      }
      if (
        lastValidatedHandle.current === handle &&
        recipientStateRef.current === "valid" &&
        recipientInfoRef.current
      ) {
        return;
      }

      const cacheKey = recipientCacheKey(handle);
      const cached = peekQueryCache<ValidateApiResult>(cacheKey);
      if (cached?.ok && isQueryCacheFresh(cacheKey, VALIDATE_STALE_MS)) {
        applyValidateResult(cached, handle);
        return;
      }

      const seq = ++validateSeq.current;
      setRecipientState("checking");
      try {
        const res = await fetchQueryCache(cacheKey, () =>
          apiFetch<ValidateApiResult>("/recipients/validate", {
            method: "POST",
            body: JSON.stringify({ username: handle }),
          }),
        );
        if (seq !== validateSeq.current) return;
        applyValidateResult(res, handle);
      } catch (err) {
        if (seq !== validateSeq.current) return;
        lastValidatedHandle.current = "";
        setRecipientState("invalid");
        setRecipientInfo(null);
        showApiErrorToast(err, locale);
      }
    },
    [applyValidateResult, locale],
  );

  const selectMyself = useCallback(() => {
    if (recipientStateRef.current === "checking") return;
    const fromMe = normalizeTelegramUsername(user?.telegram_username || "");
    const mine = fromMe || selfTelegramUsername();
    if (!mine) {
      setRecipientState("missing_self");
      setRecipientInfo(null);
      showToast(t.usernameMissingSelf, "error", 3500);
      return;
    }
    setUsername(mine);
    void validateRecipient(mine);
  }, [user?.telegram_username, validateRecipient, t.usernameMissingSelf]);

  // Debounced quote when quantity is valid (cached per quantity).
  useEffect(() => {
    if (!quantityValid) {
      setLiveQuote(null);
      setQuoteLoading(false);
      return;
    }
    const cacheKey = quoteCacheKey(quantity);
    const cached = peekQueryCache<Quote>(cacheKey);
    if (cached && isQueryCacheFresh(cacheKey, QUOTE_STALE_MS)) {
      setLiveQuote(cached);
      setQuoteLoading(false);
      return;
    }
    if (cached) {
      setLiveQuote(cached);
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
        setLiveQuote(quote);
      } catch (err) {
        if (seq !== quoteSeq.current) return;
        if (!peekQueryCache<Quote>(cacheKey)) setLiveQuote(null);
        showApiErrorToast(err, locale);
      } finally {
        if (seq === quoteSeq.current) setQuoteLoading(false);
      }
    }, QUOTE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [quantity, quantityValid, locale]);

  const pickPackage = (qty: number) => {
    setSelectedPackage(qty);
    setCustomQty("");
  };

  const onCustomQtyChange = (value: string) => {
    const next = applyIntegerInput(value);
    setCustomQty(next);
    if (next.trim()) setSelectedPackage(null);
    else setSelectedPackage(defaultPackageQty);
  };

  const clearUsername = () => {
    if (recipientStateRef.current === "checking") return;
    validateSeq.current += 1;
    lastValidatedHandle.current = "";
    setUsername("");
    setRecipientState("idle");
    setRecipientInfo(null);
  };

  const clearStars = () => {
    setCustomQty("");
    setSelectedPackage(defaultPackageQty);
  };

  const qtyIssue =
    customQty.trim() && !quantityValid
      ? quantity < minQty
        ? t.amountTooLow
        : quantity > maxQty
          ? t.amountTooHigh
          : t.invalidAmount
      : selectedPackage == null && !customQty.trim()
        ? t.starsRequired
        : "";

  const usernameIssue =
    submitAttempted || recipientState === "invalid" || recipientState === "missing_self"
      ? !usernameNormalized
        ? t.usernameRequired
        : !usernameFormatOk || recipientState === "invalid"
          ? t.invalidUsername
          : recipientState === "missing_self"
            ? t.usernameMissingSelf
            : ""
      : "";

  const canSubmit =
    !!stars &&
    recipientOk &&
    quantityValid &&
    liveQuote != null &&
    Number(liveQuote.quantity || liveQuote.amount_crypto) === quantity &&
    !quoteLoading &&
    !submitting;

  const onSubmit = async () => {
    setSubmitAttempted(true);
    if (!canSubmit || !liveQuote) {
      if (!recipientOk) void validateRecipient(username);
      return;
    }
    setSubmitting(true);
    try {
      const order = await apiFetch<Order>("/orders", {
        method: "POST",
        body: JSON.stringify({
          asset: "STARS",
          fiat_currency: "UZS",
          recipient: usernameNormalized,
          quantity,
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
  };

  if (!stars) {
    return <BuyFormSkeleton />;
  }

  const visiblePackages = useMemo(() => {
    if (packagesExpanded || packages.length <= PACKAGES_COLLAPSED) return packages;
    const head = packages.slice(0, PACKAGES_COLLAPSED);
    if (selectedPackage == null || head.some((p) => p.quantity === selectedPackage)) {
      return head;
    }
    const selected = packages.find((p) => p.quantity === selectedPackage);
    if (!selected) return head;
    return [...head.slice(0, PACKAGES_COLLAPSED - 1), selected];
  }, [packages, packagesExpanded, selectedPackage]);
  const canTogglePackages = packages.length > PACKAGES_COLLAPSED;

  const selfHandle = useMemo(
    () =>
      normalizeTelegramUsername(user?.telegram_username || "") || selfTelegramUsername(),
    [user?.telegram_username],
  );
  const isMyselfSelected =
    !!usernameNormalized && !!selfHandle && usernameNormalized === selfHandle;

  const recipientLocked = recipientState === "valid" && !!recipientInfo;
  const recipientChecking = recipientState === "checking";

  const usernameLeftIcon =
    recipientChecking ? (
      <Spinner size={18} className="text-muted" label={t.usernameChecking} />
    ) : recipientLocked ? (
      recipientInfo.photoUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={recipientInfo.photoUrl}
          alt=""
          className="h-7 w-7 rounded-full object-cover"
        />
      ) : (
        <User size={18} weight="regular" className="text-muted" aria-hidden />
      )
    ) : (
      <MagnifyingGlass size={18} className="text-muted" weight="regular" aria-hidden />
    );

  return (
    <div className="flex flex-col gap-4">
      {/* Username */}
      <section>
        <div className="mb-2 flex items-center justify-between gap-2">
          <label htmlFor="starpay-username" className="text-[12.5px] font-semibold text-foreground">
            {t.usernameLabel}
          </label>
          {!isMyselfSelected ? (
            <button
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={selectMyself}
              disabled={recipientChecking}
              className={cn(
                "text-[11.5px] font-medium text-primary hover:text-primary-hover",
                recipientChecking && "pointer-events-none opacity-40",
              )}
            >
              {t.selectMyself}
            </button>
          ) : null}
        </div>
        <div
          className={cn(
            "relative transition-opacity",
            recipientChecking && "pointer-events-none opacity-50",
          )}
        >
          {recipientLocked ? (
            <div
              className={cn(
                "starpay-field flex h-12 w-full items-center rounded-full border border-border bg-surface pl-14 pr-10",
                "text-[12.5px] font-medium text-foreground",
              )}
              aria-label={t.usernameLabel}
            >
              <span className="pointer-events-none absolute left-6 top-1/2 flex -translate-y-1/2 items-center">
                {usernameLeftIcon}
              </span>
              <span className="truncate">
                {formatPersonName(
                  recipientInfo.firstName,
                  recipientInfo.lastName,
                  `${recipientInfo.username}`,
                )}
              </span>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={clearUsername}
                disabled={recipientChecking}
                aria-label={t.clearInput}
                className="absolute right-3.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-foreground"
              >
                <X size={18} weight="bold" aria-hidden />
              </button>
            </div>
          ) : (
            <>
              <span className="pointer-events-none absolute left-5 top-1/2 flex -translate-y-1/2 items-center">
                {usernameLeftIcon}
              </span>
              <input
                id="starpay-username"
                className={cn(
                  "starpay-field h-12 w-full rounded-full border border-border bg-surface text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
                  "pl-14",
                  username.trim() ? "pr-10" : "pr-3",
                )}
                value={username}
                autoCapitalize="off"
                autoCorrect="off"
                spellCheck={false}
                placeholder={t.usernamePlaceholder}
                disabled={recipientChecking}
                aria-busy={recipientChecking || undefined}
                onChange={(e) => {
                  lastValidatedHandle.current = "";
                  setUsername(e.target.value.replace(/^@/, ""));
                  setRecipientState("idle");
                  setRecipientInfo(null);
                }}
                onBlur={() => {
                  void validateRecipient(username);
                }}
                onKeyDown={(e) => {
                  if (e.key !== "Enter") return;
                  e.preventDefault();
                  (e.currentTarget as HTMLInputElement).blur();
                }}
              />
              {username.trim() ? (
                <button
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={clearUsername}
                  disabled={recipientChecking}
                  aria-label={t.clearInput}
                  className="absolute right-3.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-foreground"
                >
                  <X size={18} weight="bold" aria-hidden />
                </button>
              ) : null}
            </>
          )}
        </div>
        <p
          className={cn(
            "mt-2 min-h-4 text-[11.5px] leading-4",
            usernameIssue ? "text-destructive" : "invisible",
          )}
          aria-live="polite"
        >
          {usernameIssue || "\u00a0"}
        </p>
      </section>

      {/* Custom stars */}
      <section>
        <label htmlFor="starpay-stars" className="mb-2 block text-[12.5px] font-semibold text-foreground">
          {t.starsLabel}
        </label>
        <div className="relative">
          <span className="pointer-events-none absolute left-5 top-1/2 flex -translate-y-1/2 items-center">
            <StarPayLogo className="h-[18px] w-[18px]" />
          </span>
          <input
            id="starpay-stars"
            inputMode="numeric"
            className={cn(
              "starpay-field h-12 w-full rounded-full border border-border bg-surface text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
              "pl-14",
              customQty.trim() || customPriceLabel || (customQty.trim() && quoteLoading)
                ? "pr-[7.5rem]"
                : "pr-3",
            )}
            value={customQty}
            placeholder={starsPlaceholder}
            onChange={(e) => onCustomQtyChange(e.target.value)}
          />
          <div className="absolute right-3.5 top-1/2 flex -translate-y-1/2 items-center gap-2">
            {customQty.trim() && !customPriceLabel && quoteLoading ? (
              <Skeleton className="h-3.5 w-16 rounded-full" />
            ) : customPriceLabel ? (
              <span className="max-w-[5.5rem] truncate text-right text-[12.5px] font-medium text-muted">
                {customPriceLabel}
              </span>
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
            qtyIssue && customQty.trim() ? "text-destructive" : "invisible",
          )}
          aria-live="polite"
        >
          {(qtyIssue && customQty.trim() ? qtyIssue : "") || "\u00a0"}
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
                {pricesLoading ? (
                  <Skeleton className="h-[22px] w-[22px] rounded-full" />
                ) : (
                  <span
                    className={cn(
                      "flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full border-2",
                      active ? "border-primary" : "border-muted",
                    )}
                    aria-hidden
                  >
                    {active ? <span className="h-2.5 w-2.5 rounded-full bg-primary" /> : null}
                  </span>
                )}
                <div className="flex-1 flex items-center justify-start gap-1.5">
                  {pricesLoading ? (
                    <Skeleton className="h-5 w-24 rounded-full" />
                  ) : (
                    <>
                      <StarPayLogo className="h-[18px] w-[18px]" />
                      <span
                        className={cn(
                          "min-w-0 text-[13px] font-semibold",
                          active ? "text-primary" : "text-foreground",
                        )}
                      >
                        {pkg.quantity}
                      </span>
                    </>
                  )}
                </div>
                {pricesLoading ? (
                  <>
                    <Skeleton className="h-5 w-20 shrink-0 rounded-full" />
                  </>
                ) : (
                  <>
                    <span
                      className={cn(
                        "shrink-0 text-[13px] font-medium",
                        active ? "text-primary" : "text-muted",
                      )}
                    >
                      {price}
                    </span>
                  </>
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

      <Button type="button" className="w-full" disabled={!canSubmit} loading={submitting} onClick={onSubmit}>
        {t.buyCta}
      </Button>
    </div>
  );
}
