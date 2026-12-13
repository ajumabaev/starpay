"use client";

import type { ReactNode } from "react";
import type { Icon } from "@phosphor-icons/react";
import {
  ArrowDown,
  ArrowUp,
  Crown,
  Gift,
  ShoppingBag,
  SlidersHorizontal,
  Storefront,
  Tag,
  WarningCircle,
} from "@phosphor-icons/react";

import { CrownIcon } from "@/components/icons/crown-icon";
import { StarsMark } from "@/components/icons/stars-mark";
import { ActionSheet } from "@/components/ui/action-sheet";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { useSheetOnboarding } from "@/lib/hooks/use-sheet-onboarding";
import { copyWithFeedback } from "@/lib/copy";
import { cn } from "@/lib/cn";
import { formatDateTimeNoSeconds } from "@/lib/datetime";
import { formatCrypto } from "@/lib/format";
import type { Locale } from "@/lib/i18n";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import {
  formatInventoryHistorySheetAmount,
  inventoryHistoryAmountClassName,
  inventoryHistoryStarsPrefix,
  inventoryHistoryAmountTone,
  inventoryHistoryDetailRows,
  inventoryHistoryIsFailed,
  inventoryHistoryOperationDisplayId,
  inventoryHistoryOperationLabelKey,
  inventoryHistoryOpStatus,
  inventoryHistoryPriceStars,
  inventoryHistoryStatusLabelKey,
  type InventoryHistoryEvent,
  type InventoryHistoryKind,
  type InventoryHistoryOpStatus,
} from "@/lib/inventory-history-ui";
import { nftPreviewProxyUrl } from "@/lib/nfts";

const STATUS_TONE: Record<InventoryHistoryOpStatus, string> = {
  completed: "text-ping-good",
  pending: "text-ping-warn",
  failed: "text-destructive",
};

const KIND_VISUALS: Record<InventoryHistoryKind, { Icon: Icon; iconBoxClass: string }> = {
  deposited: { Icon: ArrowDown, iconBoxClass: "bg-emerald-500/15 text-emerald-500" },
  claimed: { Icon: Gift, iconBoxClass: "bg-emerald-500/15 text-emerald-500" },
  listed: { Icon: Storefront, iconBoxClass: "bg-sky-500/15 text-sky-400" },
  unlisted: { Icon: Tag, iconBoxClass: "bg-zinc-500/15 text-zinc-400" },
  price_changed: { Icon: SlidersHorizontal, iconBoxClass: "bg-amber-500/15 text-amber-400" },
  sold: { Icon: Tag, iconBoxClass: "bg-cyan-500/15 text-cyan-400" },
  bought: { Icon: ShoppingBag, iconBoxClass: "bg-orange-500/15 text-orange-400" },
  withdrawn: { Icon: ArrowUp, iconBoxClass: "bg-destructive/15 text-destructive" },
  missing: { Icon: WarningCircle, iconBoxClass: "bg-destructive/15 text-destructive" },
  credited: { Icon: Gift, iconBoxClass: "bg-emerald-500/15 text-emerald-500" },
  withdraw_started: { Icon: ArrowUp, iconBoxClass: "bg-ping-warn/15 text-ping-warn" },
  withdraw_failed: { Icon: WarningCircle, iconBoxClass: "bg-destructive/15 text-destructive" },
  redeem_started: { Icon: Crown, iconBoxClass: "bg-ping-warn/15 text-ping-warn" },
  redeemed: { Icon: Crown, iconBoxClass: "bg-emerald-500/15 text-emerald-500" },
  redeem_failed: { Icon: WarningCircle, iconBoxClass: "bg-destructive/15 text-destructive" },
};

function InventoryHistoryKindIcon({
  kind,
  size = "md",
}: {
  kind: string;
  size?: "md" | "lg";
}) {
  const visual = KIND_VISUALS[kind as InventoryHistoryKind] ?? {
    Icon: Gift,
    iconBoxClass: "bg-surface-elevated text-muted-foreground",
  };
  const { Icon: IconComponent, iconBoxClass } = visual;
  if (size === "lg") {
    return (
      <span
        className={cn(
          "flex h-16 w-16 shrink-0 items-center justify-center rounded-full",
          iconBoxClass,
        )}
        aria-hidden
      >
        <IconComponent className="h-[34px] w-[34px]" weight="regular" />
      </span>
    );
  }
  return (
    <span
      className={cn(
        "flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
        iconBoxClass,
      )}
      aria-hidden
    >
      <IconComponent className="h-4 w-4" weight="regular" />
    </span>
  );
}

function InventoryHistoryPreview({
  src,
  className,
  loading,
}: {
  src: string;
  className?: string;
  loading?: "lazy" | "eager";
}) {
  return (
    <div className={cn("shrink-0 overflow-hidden rounded-[10px] bg-surface-elevated", className)}>
      <CatalogMediaImage
        src={src}
        variant="nft"
        fit="cover"
        surface={false}
        className="h-full w-full"
        loading={loading}
      />
    </div>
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

export function InventoryHistoryCard({
  event,
  t,
  locale,
  onOpen,
}: {
  event: InventoryHistoryEvent;
  t: Record<string, string>;
  locale: Locale;
  onOpen: () => void;
}) {
  const operationTitle =
    t[inventoryHistoryOperationLabelKey(event.kind)] || event.kind.replaceAll("_", " ");
  const priceStars = inventoryHistoryPriceStars(event);
  const amountTone =
    inventoryHistoryAmountTone(event.kind) ?? (priceStars != null ? "neutral" : null);
  const amountNumber =
    priceStars != null && amountTone
      ? amountTone === "credit"
        ? `+${formatCrypto(String(priceStars))}`
        : amountTone === "debit"
          ? `−${formatCrypto(String(priceStars))}`
          : formatCrypto(String(priceStars))
      : priceStars != null
        ? formatCrypto(String(priceStars))
        : "";
  const itemType = event.item_type || "nft";
  const previewSrc =
    itemType === "nft" && event.slug
      ? nftPreviewProxyUrl(event.slug)
      : (event.preview_url || "").trim();
  const failed = inventoryHistoryIsFailed(event);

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
        <InventoryHistoryKindIcon kind={event.kind} />
        {previewSrc ? (
          <InventoryHistoryPreview src={previewSrc} className="h-9 w-9 rounded-[8px]" loading="lazy" />
        ) : itemType === "premium" ? (
          <span
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[8px] bg-surface-elevated text-primary"
            aria-hidden
          >
            <CrownIcon className="h-5 w-5" color="currentColor" />
          </span>
        ) : (
          <span className="h-9 w-9 shrink-0 rounded-[8px] bg-surface-elevated" aria-hidden />
        )}
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-2">
            <p className="truncate text-sm font-semibold text-foreground">{operationTitle}</p>
            {failed ? (
              <span className="inline-flex shrink-0 items-center rounded-full bg-destructive/20 px-2 py-0.5 text-[0.6875rem] font-semibold text-destructive">
                {t.balanceOpStatus_failed}
              </span>
            ) : null}
          </div>
          <p className="text-xs text-muted-foreground">{formatWhenShort(event.created_at, locale)}</p>
        </div>
        {amountNumber ? (
          <span
            className={cn(
              "inline-flex shrink-0 items-center gap-1 text-sm font-semibold tabular-nums",
              amountTone ? inventoryHistoryAmountClassName(amountTone) : "text-foreground",
            )}
          >
            {amountNumber}
            <StarsMark className="h-4 w-4 shrink-0" />
          </span>
        ) : null}
      </div>
    </button>
  );
}

export function InventoryHistoryDetailSheet({
  event,
  open,
  onClose,
  t,
  locale,
  timezone,
}: {
  event: InventoryHistoryEvent | null;
  open: boolean;
  onClose: () => void;
  t: Record<string, string>;
  locale: Locale;
  timezone?: string | null;
}) {
  useSheetOnboarding("inventory-history-detail", open, Boolean(event));

  if (!event) return null;

  const operationTitle =
    t[inventoryHistoryOperationLabelKey(event.kind)] || event.kind.replaceAll("_", " ");
  const priceStars = inventoryHistoryPriceStars(event);
  const amountTone =
    inventoryHistoryAmountTone(event.kind) ?? (priceStars != null ? "neutral" : null);
  const amountNode =
    priceStars != null ? (
      <StarsCryptoAmount
        amount={formatInventoryHistorySheetAmount(priceStars)}
        prefix={inventoryHistoryStarsPrefix(amountTone)}
        className={cn(
          "text-xs font-semibold",
          amountTone ? inventoryHistoryAmountClassName(amountTone) : undefined,
        )}
      />
    ) : null;
  const detailRows = inventoryHistoryDetailRows(event);
  const status = inventoryHistoryOpStatus(event);
  const statusLabel = t[inventoryHistoryStatusLabelKey(status)] || status;
  const operationId = inventoryHistoryOperationDisplayId(event);

  return (
    <ActionSheet open={open} onClose={onClose} title={operationTitle} headerless>
      <div className="flex flex-col gap-6 pb-1 pt-2" data-onboard="inventory-history-detail">
        <div className="flex flex-col items-center gap-3">
          <InventoryHistoryKindIcon kind={event.kind} size="lg" />
          <h2 className="text-xl font-bold tracking-tight text-foreground">{operationTitle}</h2>
        </div>
        <div className="divide-y divide-border-subtle">
          <DetailRow
            label={t.balanceOpOperationId}
            value={<CopyableIdValue value={operationId} ariaLabel={t.balanceOpOperationId} t={t} />}
          />
          <DetailRow
            label={t.balanceOpDate}
            value={formatDateTimeNoSeconds(event.created_at, locale, timezone)}
          />
          <DetailRow
            label={t.balanceOpStatus}
            value={<span className={cn("font-semibold", STATUS_TONE[status])}>{statusLabel}</span>}
          />
          {detailRows.map((row) => {
            const rowLabel = t[row.labelKey] || row.labelKey;
            return (
              <DetailRow
                key={row.labelKey}
                label={rowLabel}
                value={
                  row.copyable ? (
                    <CopyableIdValue value={row.value} ariaLabel={rowLabel} t={t} />
                  ) : (
                    row.value
                  )
                }
              />
            );
          })}
          {amountNode ? (
            <DetailRow
              label={t.balanceOpAmount}
              value={amountNode}
            />
          ) : null}
        </div>
      </div>
    </ActionSheet>
  );
}
