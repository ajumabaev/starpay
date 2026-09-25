"use client";

import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { SpendGiftBoolIcon } from "@/components/home/spend-gift-bool-icon";
import { ActionSheet } from "@/components/ui/action-sheet";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { copyWithFeedback } from "@/lib/copy";
import { shortUsername } from "@/lib/format";
import { giftDisplayTitle, type TelegramGift } from "@/lib/gifts";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { dictionaries } from "@/lib/i18n";

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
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

  const title = giftDisplayTitle(gift, locale);
  const thumb = gift.thumb_url || gift.preview_url || "";
  const recipientFull = recipient.replace(/^@/, "");
  const handle = shortUsername(recipientFull);
  const comment = message.trim();

  return (
    <ActionSheet open={open} onClose={onClose} title={t.spendGiftConfirmTitle} titleAlign="center">
      <div className="flex flex-col gap-3 px-1 pb-2" data-onboard="spend-gift-confirm">
        <div className="flex items-center gap-3 rounded-[12px] bg-surface-elevated p-3">
          <CatalogMediaImage
            src={thumb}
            variant="gift"
            fit="contain"
            className="h-14 w-14 shrink-0 rounded-[12px] bg-surface"
            imgClassName="p-2"
            loading="lazy"
          />
          <p className="min-w-0 flex-1 text-sm font-semibold text-foreground">{title}</p>
        </div>

        <div className="divide-y divide-border/60 rounded-[12px] bg-surface-elevated px-3">
          <DetailRow
            label={t.spendGiftConfirmRecipient}
            value={
              <button
                type="button"
                onClick={() => copyWithFeedback(recipientFull, t.copied, t.actionFailed)}
                className="text-right text-xs font-medium text-primary hover:underline"
                aria-label={t.spendGiftConfirmRecipient}
                title={recipientFull}
              >
                {handle}
              </button>
            }
          />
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
          label={t.spendGiftConfirmSlide}
          confirmedLabel={t.spendGiftConfirmDone}
          onConfirm={onConfirm}
          loading={confirming}
          resetKey={open}
        />
      </div>
    </ActionSheet>
  );
}
