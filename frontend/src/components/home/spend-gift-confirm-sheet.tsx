"use client";

import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { SpendGiftBoolIcon } from "@/components/home/spend-gift-bool-icon";
import { ActionSheet } from "@/components/ui/action-sheet";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { shortUsername } from "@/lib/format";
import { giftDisplayTitle, type TelegramGift } from "@/lib/gifts";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { dictionaries } from "@/lib/i18n";

function DetailRow({
  label,
  value,
  valueClassName,
}: {
  label: string;
  value: ReactNode;
  valueClassName?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-3 py-2.5">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">
        {label}
      </span>
      <span
        className={cn(
          "min-w-0 break-all text-right text-xs font-medium text-foreground",
          valueClassName,
        )}
      >
        {value}
      </span>
    </div>
  );
}

type Props = {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void | boolean | Promise<void | boolean>;
  gift: TelegramGift;
  recipient: string;
  message?: string;
  anonymous?: boolean;
  confirming?: boolean;
};

export function SpendGiftConfirmSheet({
  open,
  onClose,
  onConfirm,
  gift,
  recipient,
  message = "",
  anonymous = false,
  confirming = false,
}: Props) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  useSheetOnboarding("spend-gift-confirm", open, true);

  const giftTitle = giftDisplayTitle(gift, locale);
  const thumb = gift.thumb_url || gift.preview_url || "";
  const recipientFull = recipient.replace(/^@/, "");
  const destinationDisplay = shortUsername(recipientFull);
  const comment = message.trim();

  const handleClose = () => {
    if (confirming) return;
    onClose();
  };

  return (
    <ActionSheet open={open} onClose={handleClose} title={t.withdrawPleaseConfirm} headerless>
      <div className="flex flex-col gap-6 px-1 pb-2 pt-1" data-onboard="spend-gift-confirm">
        <div className="flex flex-col items-center gap-3">
          <span
            className="inline-flex h-16 w-16 shrink-0 overflow-hidden rounded-full border border-border bg-surface-elevated"
            aria-hidden
          >
            <CatalogMediaImage
              src={thumb}
              variant="gift"
              fit="contain"
              className="h-full w-full"
              imgClassName="p-2"
              loading="lazy"
              surface={false}
            />
          </span>
          <h2 className="text-xl font-bold tracking-tight text-foreground">
            {t.withdrawPleaseConfirm}
          </h2>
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
                {destinationDisplay}
              </button>
            }
          />
          <DetailRow label={t.productGifts} value={giftTitle} />
          {comment ? <DetailRow label={t.spendGiftConfirmComment} value={comment} /> : null}
          <DetailRow
            label={t.spendGiftConfirmAnonymous}
            value={
              <span className="inline-flex justify-end">
                <SpendGiftBoolIcon
                  on={anonymous}
                  label={anonymous ? t.spendGiftConfirmYes : t.spendGiftConfirmNo}
                />
              </span>
            }
          />
        </div>

        <SlideToConfirm
          label={t.slideToConfirm}
          confirmedLabel={t.confirmed}
          onConfirm={onConfirm}
          loading={confirming}
          resetKey={open}
        />
      </div>
    </ActionSheet>
  );
}