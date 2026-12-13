"use client";

import { PlusCircle } from "@phosphor-icons/react";

import { ActionSheet } from "@/components/ui/action-sheet";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { StarsMark } from "@/components/icons/stars-mark";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { useAuth } from "@/components/auth-provider";
import { LocalizedLink } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { formatCrypto } from "@/lib/format";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { dictionaries } from "@/lib/i18n";

type NftBuyConfirmSheetProps = {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void | boolean | Promise<void | boolean>;
  nft: {
    name?: string;
    title?: string;
    previewUrl?: string | null;
  };
  priceLabel: string;
  confirming?: boolean;
};

export function NftBuyConfirmSheet({
  open,
  onClose,
  onConfirm,
  nft,
  priceLabel,
  confirming = false,
}: NftBuyConfirmSheetProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const title = nft.title || nft.name || t.productNfts;
  const { data: rewards, loading: balanceLoading } = useRewardsBalance(open);
  const available = rewards?.available ?? "0";

  useSheetOnboarding("nft-buy-confirm", open);

  return (
    <ActionSheet open={open} onClose={onClose} title={t.withdrawPleaseConfirm}>
      <div className="flex flex-col gap-4 px-1 pb-2" data-onboard="nft-buy-confirm">
        <div className="flex items-center gap-3 rounded-[14px] border border-border-subtle bg-surface-elevated p-3">
          <CatalogMediaImage
            src={nft.previewUrl}
            alt={title}
            variant="nft"
            fit="cover"
            className="h-20 w-20 shrink-0 rounded-[12px]"
            priority
          />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-foreground">{title}</p>
            <p className="mt-1 flex items-center gap-1 text-base font-semibold tabular-nums text-foreground">
              {priceLabel ? (
                <>
                  <StarsMark className="h-5 w-5 shrink-0" />
                  {priceLabel}
                </>
              ) : null}
            </p>
          </div>
        </div>
        <SlideToConfirm
          label={t.confirm}
          confirmedLabel={t.confirmed}
          onConfirm={onConfirm}
          loading={confirming}
          resetKey={open}
        />
        {balanceLoading && !rewards ? (
          <Skeleton className="mx-auto mt-3 h-3.5 w-28 rounded-full" />
        ) : (
          <LocalizedLink
            href="/balance/topup"
            prefetch
            onClick={onClose}
            className={cn(
              "flex items-center justify-center gap-[7px] rounded-full pt-1.5",
              "text-muted-foreground transition hover:text-foreground",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
            aria-label={t.balanceTopUp}
          >
            <span className="flex min-w-0 items-center gap-1 text-[11.5px] font-medium">
              <span className="shrink-0 leading-tight underline decoration-dotted underline-offset-4">
                {t.withdrawBalanceLabel}
              </span>
              <span className="truncate tabular-nums leading-tight">
                <StarsCryptoAmount amount={available} className="text-xs font-medium" />
              </span>
            </span>
            <PlusCircle size={22} weight="regular" className="shrink-0 text-primary" aria-hidden />
          </LocalizedLink>
        )}
      </div>
    </ActionSheet>
  );
}
