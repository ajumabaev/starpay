"use client";

import { Tag } from "@phosphor-icons/react";
import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { ActionSheet } from "@/components/ui/action-sheet";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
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

type NftUnlistConfirmSheetProps = {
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

export function NftUnlistConfirmSheet({
  open,
  onClose,
  onConfirm,
  nft,
  priceLabel,
  confirming = false,
}: NftUnlistConfirmSheetProps) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const title = nft.title || nft.name || t.productNfts;

  const handleClose = () => {
    if (confirming) return;
    onClose();
  };

  useSheetOnboarding("nft-unlist-confirm", open);

  return (
    <ActionSheet
      open={open}
      onClose={handleClose}
      title={t.withdrawPleaseConfirm}
      headerless
    >
      <div className="flex flex-col gap-6 px-1 pb-2 pt-1" data-onboard="nft-unlist-confirm">
        <div className="flex flex-col items-center gap-3">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <Tag className="h-[34px] w-[34px]" weight="regular" />
          </span>
          <h2 className="text-xl font-bold tracking-tight text-foreground">
            {t.withdrawPleaseConfirm}
          </h2>
        </div>

        <div className="divide-y divide-border-subtle">
          <DetailRow label={t.inventoryItem} value={title} />
          {priceLabel ? (
            <DetailRow
              label={t.inventoryEditPrice}
              value={<StarsCryptoAmount amount={priceLabel} className="text-xs font-medium" />}
            />
          ) : null}
        </div>

        <SlideToConfirm
          label={t.confirm}
          confirmedLabel={t.confirmed}
          onConfirm={onConfirm}
          loading={confirming}
          resetKey={open}
        />
      </div>
    </ActionSheet>
  );
}
