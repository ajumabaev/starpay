"use client";

import { X } from "@phosphor-icons/react";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { ActionSheet } from "@/components/ui/action-sheet";
import { Button } from "@/components/ui/button";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { StarsAmount, NftSaleFeeLabel } from "@/components/ui/stars-amount";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import { computeNftSaleFeeBreakdown, nftSaleFeeMinStars, nftSaleFeePercent } from "@/lib/nft-sale-fee";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { applyIntegerInput, formatInteger, stripGrouping } from "@/lib/numbers";

function DetailRow({
  label,
  value,
}: {
  label: ReactNode;
  value: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-3 py-2.5">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span className="min-w-0 break-all text-right text-xs font-medium text-foreground">
        {value}
      </span>
    </div>
  );
}

const DEFAULT_MIN_LIST_STARS = 1;
const DEFAULT_MAX_LIST_STARS = 1_000_000;
const PRICE_DEBOUNCE_MS = 400;

type NftSellSheetProps = {
  open: boolean;
  onClose: () => void;
  onSubmit: (priceStars: number) => void | boolean | Promise<void | boolean>;
  nft: {
    name?: string;
    title?: string;
    previewUrl?: string | null;
  };
  /** Prefill when editing an existing listing. */
  initialPriceStars?: number | null;
  submitting?: boolean;
};

export function NftSellSheet({
  open,
  onClose,
  onSubmit,
  nft,
  initialPriceStars = null,
  submitting = false,
}: NftSellSheetProps) {
  const { locale, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const nftTitle = nft.title || nft.name || t.productNfts;

  const minPrice = Math.max(
    1,
    Number(publicConfig?.nft_list_min_stars ?? DEFAULT_MIN_LIST_STARS) || DEFAULT_MIN_LIST_STARS,
  );
  const maxPrice = Math.max(
    minPrice,
    Number(publicConfig?.nft_list_max_stars ?? DEFAULT_MAX_LIST_STARS) || DEFAULT_MAX_LIST_STARS,
  );

  const [step, setStep] = useState<"price" | "confirm">("price");
  const [priceInput, setPriceInput] = useState("");
  /** Settled price — validation waits until typing pauses (buy-stars pattern). */
  const [committedPrice, setCommittedPrice] = useState("");

  useEffect(() => {
    if (!open) return;
    const raw = Number(initialPriceStars || 0);
    const next = raw > 0 ? applyIntegerInput(String(Math.trunc(raw))) : "";
    setPriceInput(next);
    setCommittedPrice(next);
    setStep("price");
  }, [open, initialPriceStars]);

  useEffect(() => {
    if (!open) return;
    if (!priceInput.trim()) {
      setCommittedPrice("");
      return;
    }
    const timer = window.setTimeout(() => {
      setCommittedPrice(priceInput);
    }, PRICE_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [open, priceInput]);

  const pricePending =
    stripGrouping(priceInput).trim() !== stripGrouping(committedPrice).trim();
  const priceNum = Number(stripGrouping(committedPrice) || 0);
  const priceOk =
    Number.isInteger(priceNum) && priceNum >= minPrice && priceNum <= maxPrice;

  const priceError = useMemo(() => {
    if (pricePending || !committedPrice.trim()) return null;
    if (!Number.isFinite(priceNum) || priceNum <= 0 || !Number.isInteger(priceNum)) {
      return t.invalidAmount;
    }
    if (priceNum < minPrice) return t.amountTooLow;
    if (priceNum > maxPrice) return t.amountTooHigh;
    return null;
  }, [
    committedPrice,
    maxPrice,
    minPrice,
    priceNum,
    pricePending,
    t.amountTooHigh,
    t.amountTooLow,
    t.invalidAmount,
  ]);

  const pricePlaceholder = t.starsPlaceholder
    .replace("{min}", formatInteger(minPrice))
    .replace("{max}", formatInteger(maxPrice));

  const saleBreakdown = useMemo(
    () => (priceOk ? computeNftSaleFeeBreakdown(priceNum, publicConfig) : null),
    [priceNum, priceOk, publicConfig],
  );
  const saleFeePercent = nftSaleFeePercent(publicConfig);
  const saleFeeMin = nftSaleFeeMinStars(publicConfig);
  const showSaleFeeRow =
    saleBreakdown != null && (saleFeePercent > 0 || saleFeeMin > 0);
  const canContinue = !pricePending && priceOk && !submitting;

  const handleClose = () => {
    if (submitting) return;
    onClose();
  };

  const handleContinue = () => {
    if (!canContinue) return;
    setStep("confirm");
  };

  const handleBack = () => {
    if (submitting) return;
    setStep("price");
  };

  const handleSubmit = () => {
    if (!priceOk || submitting) return false;
    return onSubmit(priceNum);
  };

  const clearPrice = () => {
    if (submitting) return;
    setPriceInput("");
    setCommittedPrice("");
  };

  useSheetOnboarding("nft-sell-price", open && step === "price");
  useSheetOnboarding("nft-sell-confirm", open && step === "confirm");

  return (
    <ActionSheet
      open={open}
      onClose={handleClose}
      title={step === "price" ? t.inventoryPriceTitle : t.withdrawPleaseConfirm}
      onBack={step === "confirm" ? handleBack : undefined}
    >
      {step === "price" ? (
        <div className="flex flex-col gap-4 px-1 pb-2" data-onboard="nft-sell-price">
          <div className="flex items-center gap-3 rounded-[14px] border border-border-subtle bg-surface-elevated p-3">
            <CatalogMediaImage
              src={nft.previewUrl}
              alt={nftTitle}
              variant="nft"
              fit="cover"
              className="h-20 w-20 shrink-0 rounded-[12px]"
              priority
            />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-foreground">{nftTitle}</p>
            </div>
          </div>

          <section>
            <div className="mb-2 flex items-center justify-between gap-2">
              <label
                htmlFor="starpay-nft-sell-price"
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
                id="starpay-nft-sell-price"
                type="text"
                inputMode="numeric"
                autoComplete="off"
                value={priceInput}
                onChange={(e) => setPriceInput(applyIntegerInput(e.target.value))}
                placeholder={pricePlaceholder}
                aria-invalid={!!priceError}
                disabled={submitting}
                className={cn(
                  "starpay-field h-12 w-full rounded-full border border-border bg-surface text-[12.5px] font-medium text-foreground outline-none focus:border-primary",
                  "pl-14",
                  priceInput.trim() ? "pr-10" : "pr-3",
                )}
              />
              {priceInput.trim() ? (
                <button
                  type="button"
                  onClick={clearPrice}
                  disabled={submitting}
                  aria-label={t.clearInput}
                  className="absolute right-3.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted hover:text-foreground"
                >
                  <X size={18} weight="bold" aria-hidden />
                </button>
              ) : null}
            </div>
            <p
              className={cn(
                "mt-2 min-h-4 text-[11.5px] leading-4",
                priceError ? "text-destructive" : "invisible",
              )}
              aria-live="polite"
            >
              {priceError || "\u00a0"}
            </p>
          </section>

          <Button type="button" disabled={!canContinue} onClick={handleContinue}>
            {t.withdrawContinue}
          </Button>
        </div>
      ) : (
        <div className="flex flex-col gap-4 px-1 pb-2" data-onboard="nft-sell-confirm">
          <div className="flex items-center gap-3 rounded-[14px] border border-border-subtle bg-surface-elevated p-3">
            <CatalogMediaImage
              src={nft.previewUrl}
              alt={nftTitle}
              variant="nft"
              fit="cover"
              className="h-20 w-20 shrink-0 rounded-[12px]"
              priority
            />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-foreground">{nftTitle}</p>
            </div>
          </div>

          <div className="divide-y divide-border-subtle">
            <DetailRow
              label={t.nftSaleConfirmPrice}
              value={<StarsAmount amount={priceNum} />}
            />
            {showSaleFeeRow && saleBreakdown ? (
              <DetailRow
                label={
                  <NftSaleFeeLabel
                    beforeMinTemplate={t.nftSaleFeeLabelBeforeMin}
                    afterMin={t.nftSaleFeeLabelAfterMin}
                    percent={saleFeePercent}
                    minStars={saleFeeMin}
                  />
                }
                value={<StarsAmount amount={saleBreakdown.fee} />}
              />
            ) : null}
            {saleBreakdown ? (
              <DetailRow
                label={t.nftSaleYouReceive}
                value={<StarsAmount amount={saleBreakdown.net} />}
              />
            ) : null}
          </div>

          <SlideToConfirm
            label={t.confirm}
            confirmedLabel={t.confirmed}
            onConfirm={handleSubmit}
            loading={submitting}
            disabled={!priceOk}
            resetKey={`${open}:${step}`}
          />
        </div>
      )}
    </ActionSheet>
  );
}
