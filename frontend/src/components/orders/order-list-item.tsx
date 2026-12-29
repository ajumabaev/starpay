"use client";

import { useState, type ReactNode } from "react";

import { useAuth } from "@/components/auth-provider";
import { OrderStatusBadge } from "@/components/orders/order-status-badge";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { StarsCryptoAmount } from "@/components/ui/stars-amount";
import { LocalizedLink, useLocalizedRouter } from "@/components/ui/localized-link";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { formatDateTimeNoSeconds } from "@/lib/datetime";
import { formatCrypto, shortUsername } from "@/lib/format";
import { formatUzsAsDisplay } from "@/lib/fx-display";
import { giftDisplayTitle } from "@/lib/gifts";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { dictionaries, premiumPeriodLabel, type Locale } from "@/lib/i18n";
import { nftListThumbUrl } from "@/lib/nfts";
import { formatOrderNumber, orderQuantity, type Order } from "@/lib/orders";
import { isManualPremiumShopOrder, openPremiumManualSupportNow } from "@/lib/premium-manual-support";
import { copyWithFeedback } from "@/lib/copy";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import { showToast } from "@/lib/toast-store";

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

/** Expanded gift block — same layout as premium-service OrderGiftRow. */
function OrderGiftDetail({
  order,
  locale,
}: {
  order: Order;
  locale: Locale;
}) {
  const t = dictionaries[locale];
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const title = giftDisplayTitle(order.gift, locale) || t.productGifts;
  const thumb = order.gift?.thumb_url || "";
  const giftId = (order.gift?.telegram_gift_id || "").trim();
  // Book order total only — fees / unique P2P digits live on the pay page.
  const costAmount = order.amount_fiat;
  const costLabel =
    costAmount != null && String(costAmount).length > 0
      ? formatUzsAsDisplay(costAmount, currencyId, publicConfig, locale)
      : "-";

  const content = (
    <>
      <CatalogMediaImage
        src={thumb}
        variant="gift"
        fit="contain"
        className="h-20 w-20 shrink-0 rounded-[12px] bg-surface-elevated"
        imgClassName="p-2"
        loading="lazy"
      />
      <div className="flex min-w-0 flex-1 flex-col gap-2 py-1">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-xs font-medium text-foreground">{title}</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-muted-foreground">{t.quantity}</span>
          <span className="text-xs font-medium text-foreground">1</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-muted-foreground">{t.cost}</span>
          <span className="text-xs font-medium text-foreground">{costLabel}</span>
        </div>
      </div>
    </>
  );

  const rowClassName = "flex items-center gap-4 py-1";

  if (giftId) {
    return (
      <LocalizedLink
        href={`/gifts/${encodeURIComponent(giftId)}`}
        className={cn(
          rowClassName,
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
      >
        {content}
      </LocalizedLink>
    );
  }

  return <div className={rowClassName}>{content}</div>;
}

function OrderNftDetail({
  order,
  locale,
}: {
  order: Order;
  locale: Locale;
}) {
  const t = dictionaries[locale];
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const title =
    (order.nft?.name || order.nft?.title || "").trim() || t.productNfts;
  const slug = (order.nft?.slug || "").trim();
  const thumb = nftListThumbUrl({
    thumb_url: order.nft?.thumb_url,
    slug,
    address: slug,
    id: slug,
  });
  // Book order total only — fees / unique P2P digits live on the pay page.
  const costAmount = order.amount_fiat;
  const costLabel =
    costAmount != null && String(costAmount).length > 0
      ? formatUzsAsDisplay(costAmount, currencyId, publicConfig, locale)
      : "-";

  const content = (
    <>
      <CatalogMediaImage
        src={thumb}
        variant="nft"
        fit="cover"
        className="h-20 w-20 shrink-0 rounded-[12px] bg-surface-elevated"
        loading="lazy"
      />
      <div className="flex min-w-0 flex-1 flex-col gap-2 py-1">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-xs font-medium text-foreground">{title}</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-muted-foreground">{t.quantity}</span>
          <span className="text-xs font-medium text-foreground">1</span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-muted-foreground">{t.cost}</span>
          <span className="text-xs font-medium text-foreground">{costLabel}</span>
        </div>
      </div>
    </>
  );

  const rowClassName = "flex items-center gap-4 py-1";

  if (slug) {
    return (
      <LocalizedLink
        href={`/nfts/${encodeURIComponent(slug)}`}
        className={cn(
          rowClassName,
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        )}
      >
        {content}
      </LocalizedLink>
    );
  }

  return <div className={rowClassName}>{content}</div>;
}

function isGiftOrder(order: Order): boolean {
  return (
    (order.product_type || "").toLowerCase() === "gifts" ||
    order.asset?.toUpperCase() === "GIFTS" ||
    Boolean(order.gift?.telegram_gift_id)
  );
}

function isNftOrder(order: Order): boolean {
  return (
    (order.product_type || "").toLowerCase() === "nft" ||
    order.asset?.toUpperCase() === "NFT" ||
    Boolean(order.nft?.slug)
  );
}

function isPremiumOrder(order: Order): boolean {
  return (
    (order.product_type || "").toLowerCase() === "premium" ||
    order.asset?.toUpperCase() === "PREMIUM"
  );
}

export function OrderListItem({
  order,
  locale,
  timeZone,
  onChanged,
  detailsExpanded,
  onDetailsExpandedChange,
}: {
  order: Order;
  locale: Locale;
  timeZone?: string | null;
  onChanged?: () => void;
  /** Controlled gift/NFT expand — only one open across the list. */
  detailsExpanded?: boolean;
  onDetailsExpandedChange?: (open: boolean) => void;
}) {
  const t = dictionaries[locale];
  const { publicConfig } = useAuth();
  const { currencyId } = useAppCurrency();
  const router = useLocalizedRouter();
  const paymentMethods = resolvePaymentMethods(publicConfig);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [uncontrolledExpanded, setUncontrolledExpanded] = useState(false);
  const controlled = typeof detailsExpanded === "boolean";
  const expanded = controlled ? detailsExpanded : uncontrolledExpanded;
  const setExpanded = (open: boolean) => {
    if (controlled) onDetailsExpandedChange?.(open);
    else setUncontrolledExpanded(open);
  };
  const canPay = order.can_pay;
  const canCancel = order.can_cancel ?? order.can_pay;
  const canReport =
    isManualPremiumShopOrder(order) &&
    (order.status === "paid" ||
      order.status === "fulfilling" ||
      order.status === "swapping" ||
      order.status === "sending" ||
      order.status === "frozen");
  const payCurrency = order.payment?.fiat_currency || order.fiat_currency;
  // List "Итого" is always the order book amount. Charge (fee / unique digits)
  // is shown only on the payment screen after a method is chosen.
  const totalAmount = order.amount_fiat;
  const totalDisplay =
    totalAmount != null && String(totalAmount).length > 0
      ? formatUzsAsDisplay(totalAmount, currencyId, publicConfig, locale)
      : "-";
  const gift = isGiftOrder(order);
  const nft = isNftOrder(order);
  const premium = isPremiumOrder(order);

  const onCancel = async () => {
    setCancelling(true);
    try {
      await apiFetch<Order>(`/orders/${order.id}/cancel`, { method: "POST" });
      setConfirmOpen(false);
      showToast(t.orderToast_cancelled, "success", 3500, `order-cancel:${order.id}`, false);
      onChanged?.();
    } catch (error) {
      showApiErrorToast(error, locale);
    } finally {
      setCancelling(false);
    }
  };

  const recipientFull = (order.recipient || order.destination_address || "").replace(/^@/, "");
  const recipientDisplay = shortUsername(recipientFull);
  const copyRecipient = () => {
    copyWithFeedback(recipientFull, t.copied, t.actionFailed);
  };

  const openPaySheet = () => {
    void startPayFlow(
      {
        kind: "order",
        id: order.id,
        amount: String(totalAmount || ""),
        currency: String(payCurrency || "UZS"),
        payPath: `/orders/${order.id}/pay`,
      },
      paymentMethods,
      (path) => router.push(path),
    ).catch((error) => showApiErrorToast(error, locale));
  };

  const openSupportReport = () => {
    const opened = openPremiumManualSupportNow({
      order,
      supportUrl: publicConfig?.support_url,
      textTemplate: t.premiumManualSupportText,
    });
    if (!opened) showToast(t.actionFailed, "error");
  };

  const orderTypeLabel = premium
    ? t.productPremium
    : gift
      ? t.balanceOpType_gift
      : nft
        ? t.productNfts
        : t.productStars;
  const quantityLabel = premium ? t.period : t.quantity;
  const quantityValue: ReactNode = premium
    ? premiumPeriodLabel(t, Number(orderQuantity(order)))
    : nft
      ? t.nftQuantityOne
      : (
          <StarsCryptoAmount
            amount={orderQuantity(order)}
            className="text-xs font-medium text-foreground"
          />
        );

  return (
    <>
      <article className="rounded-[12px] bg-surface px-3 pt-3.5 pb-2">
        <div className="flex items-center justify-between gap-2">
          {canPay ? (
            <button
              type="button"
              onClick={openPaySheet}
              className={cn(
                "min-w-0 truncate text-left text-sm font-semibold text-foreground",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
            >
              {formatOrderNumber(order)}
            </button>
          ) : (
            <span className="min-w-0 truncate text-sm font-semibold text-foreground">
              {formatOrderNumber(order)}
            </span>
          )}

          <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
            {canCancel ? (
              <button
                type="button"
                onClick={() => setConfirmOpen(true)}
                className={cn(
                  "inline-flex h-8 items-center justify-center rounded-full px-3",
                  "bg-surface-elevated text-[0.6875rem] font-semibold text-foreground",
                  "transition hover:bg-surface-hover",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                )}
              >
                {t.cancel}
              </button>
            ) : null}

            {canPay ? (
              <button
                type="button"
                onClick={openPaySheet}
                className={cn(
                  "inline-flex h-8 items-center justify-center rounded-full px-3",
                  "bg-primary text-[0.6875rem] font-semibold text-primary-foreground",
                  "transition hover:bg-primary-hover",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                )}
              >
                {t.payCta}
              </button>
            ) : canReport ? (
              <button
                type="button"
                onClick={openSupportReport}
                className={cn(
                  "inline-flex h-8 items-center justify-center rounded-full px-3",
                  "bg-primary text-[0.6875rem] font-semibold text-primary-foreground",
                  "transition hover:bg-primary-hover",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                )}
              >
                {t.orderReportCta}
              </button>
            ) : (
              <OrderStatusBadge
                status={order.status}
                locale={locale}
                className="h-8 rounded-full px-3"
              />
            )}
          </div>
        </div>

        <div className="mt-2.5 divide-y divide-border-subtle">
          <DetailRow
            label={t.createdAt}
            value={formatDateTimeNoSeconds(order.created_at, locale, timeZone)}
          />
          <div className="flex items-start justify-between gap-3 py-2">
            <span className="shrink-0 text-[11px] font-medium tracking-wide text-muted-foreground">{t.recipient}</span>
            <button
              type="button"
              onClick={copyRecipient}
              className="min-w-0 break-all text-right text-xs font-medium text-primary hover:underline"
              aria-label={t.recipient}
              title={recipientFull}
            >
              {recipientDisplay}
            </button>
          </div>
          <DetailRow label={t.balanceOpDetail_type} value={orderTypeLabel} />
          {gift ? null : <DetailRow label={quantityLabel} value={quantityValue} />}
          <DetailRow label={t.total} value={totalDisplay} />
        </div>

        {gift ? (
          <div className="mt-1 border-t border-border-subtle">
            {expanded ? (
              <div className="mt-3 mb-1 px-0.5">
                <OrderGiftDetail order={order} locale={locale} />
              </div>
            ) : null}
            <button
              type="button"
              onClick={() => setExpanded(!expanded)}
              className={cn(
                "flex w-full items-center justify-center py-3.5 text-sm font-medium text-primary",
                "transition hover:opacity-90",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
            >
              {expanded ? t.close : t.showGift}
            </button>
          </div>
        ) : null}

        {nft ? (
          <div className="mt-1 border-t border-border-subtle">
            {expanded ? (
              <div className="mt-3 mb-1 px-0.5">
                <OrderNftDetail order={order} locale={locale} />
              </div>
            ) : null}
            <button
              type="button"
              onClick={() => setExpanded(!expanded)}
              className={cn(
                "flex w-full items-center justify-center py-3.5 text-sm font-medium text-primary",
                "transition hover:opacity-90",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              )}
            >
              {expanded ? t.close : t.showNft}
            </button>
          </div>
        ) : null}
      </article>

      <ConfirmModal
        open={confirmOpen}
        onClose={() => {
          if (!cancelling) setConfirmOpen(false);
        }}
        description={t.cancelOrderText}
        onConfirm={() => void onCancel()}
        loading={cancelling}
      />
    </>
  );
}
