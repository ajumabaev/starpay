"use client";

import type { ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { CrownIcon } from "@/components/icons/crown-icon";
import { ActionSheet } from "@/components/ui/action-sheet";
import { SlideToConfirm } from "@/components/ui/slide-to-confirm";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { shortUsername } from "@/lib/format";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";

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
  premiumMonths: number;
  recipient: string;
  confirming?: boolean;
};

export function InventoryPremiumConfirmSheet({
  open,
  onClose,
  onConfirm,
  premiumMonths,
  recipient,
  confirming = false,
}: Props) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const periodLabel = premiumPeriodLabel(t, premiumMonths);
  const recipientFull = recipient.replace(/^@/, "");
  const destinationDisplay = shortUsername(recipientFull);

  const handleClose = () => {
    if (confirming) return;
    onClose();
  };

  return (
    <ActionSheet open={open} onClose={handleClose} title={t.withdrawPleaseConfirm} headerless>
      <div className="flex flex-col gap-6 px-1 pb-2 pt-1">
        <div className="flex flex-col items-center gap-3">
          <span
            className="inline-flex h-16 w-16 shrink-0 items-center justify-center rounded-full text-primary"
            style={{ backgroundColor: "color-mix(in srgb, var(--primary) 18%, transparent)" }}
            aria-hidden
          >
            <CrownIcon className="h-9 w-9" color="currentColor" />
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
          <DetailRow label={t.period} value={periodLabel} />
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