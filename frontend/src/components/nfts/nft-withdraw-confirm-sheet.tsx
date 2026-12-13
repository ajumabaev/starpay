"use client";

import { PlusCircle } from "@phosphor-icons/react";
import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { ActionSheet } from "@/components/ui/action-sheet";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { LocalizedLink } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { StarsAmount, StarsCryptoAmount } from "@/components/ui/stars-amount";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { formatCrypto, shortUsername } from "@/lib/format";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { dictionaries } from "@/lib/i18n";

function DetailRow({
  label,
  value,
}: {
  label: string;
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

type NftWithdrawConfirmSheetProps = {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void | boolean | Promise<void | boolean>;
  nft: {
    name?: string;
    title?: string;
    previewUrl?: string | null;
  };
  recipient: string;
  /** Admin-configured Stars fee for custody transfer (0 = hidden). */
  feeStars?: number;
  confirming?: boolean;
};

export function NftWithdrawConfirmSheet({
  open,
  onClose,
  onConfirm,
  nft,
  recipient,
  feeStars = 25,
  confirming = false,
}: NftWithdrawConfirmSheetProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const title = nft.title || nft.name || t.productNfts;
  const recipientFull = recipient.replace(/^@/, "");
  const handle = shortUsername(recipientFull);
  const fee = Math.max(0, Number(feeStars) || 0);
  const { data: rewards, loading: balanceLoading } = useRewardsBalance(open);
  const available = rewards?.available ?? "0";

  const handleClose = () => {
    if (confirming) return;
    onClose();
  };

  useSheetOnboarding("nft-withdraw-confirm", open);

  return (
    <ActionSheet open={open} onClose={handleClose} title={t.withdrawPleaseConfirm}>
      <div className="flex flex-col gap-4 px-1 pb-2" data-onboard="nft-withdraw-confirm">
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
          </div>
        </div>

        <div className="divide-y divide-border-subtle">
          <DetailRow
            label={t.destination}
            value={
              <button
                type="button"
                onClick={() => copyWithFeedback(recipientFull, t.copied, t.actionFailed)}
                className="text-right text-xs font-medium text-primary hover:underline"
                aria-label={t.destination}
                title={recipientFull}
              >
                {handle}
              </button>
            }
          />
          {fee > 0 ? (
            <DetailRow label={t.nftWithdrawFeeLabel} value={<StarsAmount amount={fee} />} />
          ) : null}
        </div>

        <SlideToConfirm
          label={t.confirm}
          confirmedLabel={t.confirmed}
          onConfirm={onConfirm}
          loading={confirming}
          resetKey={open}
        />

        {balanceLoading && !rewards ? (
          <Skeleton className="mx-auto mt-1 h-3.5 w-28 rounded-full" />
        ) : (
          <LocalizedLink
            href="/balance/topup"
            prefetch
            onClick={handleClose}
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
