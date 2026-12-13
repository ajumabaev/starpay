"use client";

import type { ReactNode } from "react";
import type { Icon } from "@phosphor-icons/react";
import {
  ArrowCounterClockwise,
  ArrowDown,
  ArrowUp,
  Coins,
  ShoppingBag,
  SlidersHorizontal,
  Tag,
} from "@phosphor-icons/react";

import { useAuth, type PublicConfig } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { ActionSheet } from "@/components/ui/action-sheet";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import type { RewardLedgerEntry } from "@/lib/balance";
import {
  formatLedgerAmountText,
  formatLedgerSheetAmount,
  ledgerAmountClassName,
  ledgerAmountTone,
  ledgerStarsPrefix,
  ledgerCategory,
  ledgerCategoryLabelKey,
  ledgerDetailRows,
  ledgerEntryStatus,
  ledgerIsFailed,
  ledgerOperationTypeLabelKey,
  ledgerStatusLabelKey,
  type LedgerCategory,
  type LedgerDetailRow,
  type LedgerOpStatus,
} from "@/lib/balance-ledger-ui";
import { copyWithFeedback } from "@/lib/copy";
import { cn } from "@/lib/cn";
import { formatDateTimeNoSeconds } from "@/lib/datetime";
import { formatCrypto, shortUsername } from "@/lib/format";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import type { Locale } from "@/lib/i18n";
import { premiumPeriodLabel } from "@/lib/i18n";
import type { AppCurrencyId } from "@/lib/i18n/locale";

const CATEGORY_VISUALS: Record<
  LedgerCategory,
  { Icon: Icon; iconClass: string }
> = {
  topup: { Icon: ArrowDown, iconClass: "bg-emerald-500/15 text-emerald-500" },
  withdraw: { Icon: ArrowUp, iconClass: "bg-destructive/15 text-destructive" },
  refund: { Icon: ArrowCounterClockwise, iconClass: "bg-sky-500/15 text-sky-400" },
  reward: { Icon: Coins, iconClass: "bg-amber-500/15 text-amber-400" },
  sale: { Icon: Tag, iconClass: "bg-cyan-500/15 text-cyan-400" },
  purchase: { Icon: ShoppingBag, iconClass: "bg-orange-500/15 text-orange-400" },
  adjustment: { Icon: SlidersHorizontal, iconClass: "bg-zinc-500/15 text-zinc-400" },
};

const LEDGER_STATUS_TONE: Record<LedgerOpStatus, string> = {
  completed: "text-ping-good",
  pending: "text-ping-warn",
  failed: "text-destructive",
};

function LedgerCategoryIcon({
  category,
  size = "md",
}: {
  category: LedgerCategory;
  size?: "md" | "lg";
}) {
  const visual = CATEGORY_VISUALS[category] ?? { Icon: Coins, iconClass: "bg-surface-elevated text-muted-foreground" };
  const { Icon: IconComponent, iconClass } = visual;
  return (
    <span
      className={cn(
        "flex shrink-0 items-center justify-center rounded-full",
        size === "lg" ? "h-16 w-16" : "h-11 w-11",
        iconClass,
      )}
      aria-hidden
    >
      <IconComponent
        className={size === "lg" ? "h-[34px] w-[34px]" : "h-[22px] w-[22px]"}
        weight="regular"
      />
    </span>
  );
}

function formatWhenShort(iso: string, locale: Locale): string {
  try {
    return new Intl.DateTimeFormat(locale === "uz" ? "uz-UZ" : locale === "ru" ? "ru-RU" : "en-GB", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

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
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">{label}</span>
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

function CopyableIdValue({
  value,
  ariaLabel,
  t,
}: {
  value: string;
  ariaLabel: string;
  t: Record<string, string>;
}) {
  return (
    <button
      type="button"
      className="text-right font-mono text-xs text-primary hover:underline"
      onClick={() => copyWithFeedback(value, t.copied, t.actionFailed)}
      aria-label={ariaLabel}
    >
      {value}
    </button>
  );
}

function RecipientDetailRow({
  recipient,
  t,
}: {
  recipient: string;
  t: Record<string, string>;
}) {
  const recipientFull = recipient.replace(/^@/, "");
  const recipientDisplay = shortUsername(recipientFull);

  return (
    <div className="flex items-start justify-between gap-3 py-2">
      <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">{t.recipient}</span>
      <button
        type="button"
        onClick={() => copyWithFeedback(recipientFull, t.copied, t.actionFailed)}
        className="min-w-0 break-all text-right text-xs font-medium text-primary hover:underline"
        aria-label={t.recipient}
        title={recipientFull}
      >
        {recipientDisplay}
      </button>
    </div>
  );
}

function LedgerOpStatusValue({
  status,
  t,
}: {
  status: LedgerOpStatus;
  t: Record<string, string>;
}) {
  return (
    <span className={cn("font-semibold", LEDGER_STATUS_TONE[status])}>
      {t[ledgerStatusLabelKey(status)] || status}
    </span>
  );
}

function formatDetailRowValue(
  row: LedgerDetailRow,
  entry: RewardLedgerEntry,
  currencyId: AppCurrencyId,
  publicConfig: PublicConfig | null | undefined,
  locale: Locale,
  t: Record<string, string>,
): string {
  if (row.labelKey === "period") {
    const months = Number(row.value);
    if (Number.isFinite(months) && months > 0) return premiumPeriodLabel(t, months);
  }
  if (row.labelKey === "balanceOpDetail_payment") {
    const fiat = String(entry.metadata?.amount_fiat ?? "").trim();
    if (fiat) return formatUzsAsDisplay(fiat, currencyId, publicConfig, locale);
  }
  return row.value;
}

export function BalanceLedgerCard({
  entry,
  t,
  locale,
  onOpen,
}: {
  entry: RewardLedgerEntry;
  t: Record<string, string>;
  locale: Locale;
  onOpen: () => void;
}) {
  const category = ledgerCategory(entry.reason);
  const label = t[ledgerCategoryLabelKey(category)] || category;
  const amountTone = ledgerAmountTone(entry);
  const amountText = formatLedgerAmountText(formatCrypto(entry.amount), amountTone);
  const failed = ledgerIsFailed(entry);

  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        "flex h-[72px] w-full items-center rounded-full bg-surface pl-4 pr-6 text-left",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
        failed && "opacity-55",
      )}
    >
      <div className="flex w-full items-center gap-3">
        <LedgerCategoryIcon category={category} />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-2">
            <p className="truncate text-sm font-semibold text-foreground">{label}</p>
            {failed ? (
              <span className="inline-flex shrink-0 items-center rounded-full bg-destructive/20 px-2 py-0.5 text-[0.6875rem] font-semibold text-destructive">
                {t.balanceOpStatus_failed}
              </span>
            ) : null}
          </div>
          <p className="text-xs text-muted-foreground">{formatWhenShort(entry.created_at, locale)}</p>
        </div>
        <span
          className={cn(
            "inline-flex shrink-0 items-center gap-1 text-sm font-semibold tabular-nums",
            ledgerAmountClassName(amountTone),
          )}
        >
          {amountText}
          <StarsMark className="h-4 w-4 shrink-0" />
        </span>
      </div>
    </button>
  );
}

export function BalanceLedgerDetailSheet({
  entry,
  open,
  onClose,
  t,
  locale,
}: {
  entry: RewardLedgerEntry | null;
  open: boolean;
  onClose: () => void;
  t: Record<string, string>;
  locale: Locale;
}) {
  const { user, publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();

  useSheetOnboarding("balance-ledger-detail", open, Boolean(entry));

  if (!entry) return null;

  const category = ledgerCategory(entry.reason);
  const title = t[ledgerCategoryLabelKey(category)] || category;
  const status = ledgerEntryStatus(entry);
  const detailRows = ledgerDetailRows(entry, locale);
  const operationTypeKey = ledgerOperationTypeLabelKey(entry);
  const operationId = String(entry.id);
  const symbol = (entry.asset_symbol || "STARS").toUpperCase();
  const amountTone = ledgerAmountTone(entry);
  const sheetAmount =
    symbol === "STARS" ? (
      <StarsCryptoAmount
        amount={formatLedgerSheetAmount(entry)}
        prefix={ledgerStarsPrefix(amountTone)}
        className={cn("text-xs font-semibold", ledgerAmountClassName(amountTone))}
      />
    ) : (
      formatLedgerSheetAmount(entry)
    );
  const recipientRow = detailRows.find((row) => row.labelKey === "recipient");
  const otherDetailRows = detailRows.filter((row) => row.labelKey !== "recipient");

  return (
    <ActionSheet open={open} onClose={onClose} title={title} headerless>
      <div className="flex flex-col gap-6 pb-1 pt-2" data-onboard="balance-ledger-detail">
        <div className="flex flex-col items-center gap-3">
          <LedgerCategoryIcon category={category} size="lg" />
          <h2 className="text-xl font-bold tracking-tight text-foreground">{title}</h2>
        </div>
        <div className="divide-y divide-border-subtle">
          <DetailRow
            label={t.balanceOpOperationId}
            value={<CopyableIdValue value={operationId} ariaLabel={t.balanceOpOperationId} t={t} />}
          />
          <DetailRow
            label={t.balanceOpDate}
            value={formatDateTimeNoSeconds(entry.created_at, locale, user?.timezone)}
          />
          <DetailRow
            label={t.balanceOpStatus}
            value={<LedgerOpStatusValue status={status} t={t} />}
          />
          {operationTypeKey ? (
            <DetailRow label={t.balanceOpDetail_type} value={t[operationTypeKey] || operationTypeKey} />
          ) : null}
          {recipientRow ? <RecipientDetailRow recipient={recipientRow.value} t={t} /> : null}
          {otherDetailRows.map((row) => {
            const rowLabel = t[row.labelKey] || row.labelKey;
            const rowValue = formatDetailRowValue(row, entry, currencyId, publicConfig, locale, t);
            return (
              <DetailRow
                key={row.labelKey}
                label={rowLabel}
                value={
                  row.copyable ? (
                    <CopyableIdValue value={rowValue} ariaLabel={rowLabel} t={t} />
                  ) : (
                    rowValue
                  )
                }
              />
            );
          })}
          <DetailRow label={t.balanceOpAmount} value={sheetAmount} />
        </div>
      </div>
    </ActionSheet>
  );
}
