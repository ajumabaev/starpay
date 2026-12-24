export type FiatCurrency = "UZS" | "RUB" | "USD";

export type AmountMode = "crypto" | "fiat";

export type OrderStatus =
  | "quote"
  | "pending_payment"
  | "paid"
  | "fulfilling"
  | "swapping"
  | "sending"
  | "completed"
  | "failed"
  | "cancelled"
  | "expired";

export type Asset = {
  symbol: string;
  name: string;
  decimals: number;
  icon_url: string;
  min_buy_amount: string;
  max_buy_amount: string;
  product_type?: string;
};

export type StarsPackage = {
  quantity: number;
  is_default: boolean;
  sort_order: number;
};

/** Public quote from POST /orders/quote — amounts + expiry only. */
export type Quote = {
  quantity?: number;
  amount_crypto: string;
  amount_fiat: string;
  fiat_currency: FiatCurrency | string;
  expires_at: string;
  volume_discount_percent?: string;
  subscription_discount_percent?: string;
  /** Pre-discount fiat — use for the displayed market rate only. */
  amount_fiat_before_discount?: string;
  subscription_plan_code?: string;
};

export type VolumeDiscountTier = { min_qty: number; percent: string | number }[];

/** Highest tier with min_qty ≤ quantity (0–50). */
export function resolveVolumeDiscountPercent(
  tiers: VolumeDiscountTier | null | undefined,
  quantity: number,
): number {
  const qty = Number(quantity);
  if (!tiers?.length || !Number.isFinite(qty) || qty <= 0) return 0;
  const sorted = tiers
    .map((row) => ({
      min: Number(row.min_qty),
      pct: Number(row.percent),
    }))
    .filter((row) => Number.isFinite(row.min) && row.min > 0 && Number.isFinite(row.pct))
    .sort((a, b) => a.min - b.min);
  let best = 0;
  for (const row of sorted) {
    if (row.min <= qty) best = Math.min(50, Math.max(0, row.pct));
    else break;
  }
  return best;
}

/** Retail → volume % → subscription %. */
export function applyStackedDiscounts(
  baseFiat: number,
  volumePercent: number,
  subscriptionPercent: number,
): number {
  let value = baseFiat;
  if (!Number.isFinite(value) || value <= 0) return 0;
  if (volumePercent > 0) value *= (100 - volumePercent) / 100;
  if (subscriptionPercent > 0) value *= (100 - subscriptionPercent) / 100;
  return value;
}

/** Prefer volume badge; fall back to subscription. Empty if none.
 * Prefer {@link formatDiscountBadge} for Stars/Premium package rows (volume only).
 */
export function quoteDiscountBadge(
  volumePercent: string | number | null | undefined,
  subscriptionPercent: string | number | null | undefined,
): string {
  const vol = formatDiscountBadge(volumePercent);
  if (vol) return vol;
  return formatDiscountBadge(subscriptionPercent);
}

/** Real (pre-discount) rate vs pay (post-discount) rate from a quote. */
export function quoteRates(quote: Quote): { displayRate: number; payRate: number } | null {
  const crypto = Number(quote.amount_crypto);
  const payFiat = Number(quote.amount_fiat);
  if (!Number.isFinite(crypto) || crypto <= 0 || !Number.isFinite(payFiat) || payFiat <= 0) {
    return null;
  }
  const beforeRaw = quote.amount_fiat_before_discount;
  const before = beforeRaw != null && beforeRaw !== "" ? Number(beforeRaw) : NaN;
  const displayFiat = Number.isFinite(before) && before > 0 ? before : payFiat;
  return { displayRate: displayFiat / crypto, payRate: payFiat / crypto };
}

/** Badge text like `-5%` from quote percent string; empty if none. */
export function formatDiscountBadge(percent: string | number | null | undefined): string {
  const n = typeof percent === "number" ? percent : Number(percent);
  if (!Number.isFinite(n) || n <= 0) return "";
  const rounded = Math.round(n * 100) / 100;
  const label = Number.isInteger(rounded) ? String(rounded) : String(rounded);
  return `-${label}%`;
}

export type OrderPayment = {
  amount_to_pay: string;
  fiat_currency: string;
  /** Full PAN — required for pay-page / bottom-nav copy. */
  card?: { number: string; holder_name: string; last4: string } | null;
};

export type Order = {
  id: string;
  /** Public sequential number for UI / support; UUID `id` remains the API key. */
  number: number;
  status: OrderStatus | string;
  asset: string;
  product_type?: string;
  quantity?: number;
  amount_crypto: string;
  recipient?: string;
  destination_address: string;
  fiat_currency: string;
  amount_fiat: string;
  failure_reason: string;
  /** Machine code from fulfill (e.g. INSUFFICIENT_TREASURY) for localized toasts. */
  failure_code?: string;
  created_at: string;
  can_pay: boolean;
  can_cancel?: boolean;
  payment: OrderPayment | null;
  risk_review?: boolean;
  meta_safe?: { risk_review?: boolean };
  gift?: {
    telegram_gift_id?: string;
    star_count?: number;
    title_en?: string;
    title_ru?: string;
    title_uz?: string;
    anonymous?: boolean;
    message?: string;
    media_revision_id?: string;
    preview_url?: string;
    animated_url?: string;
    thumb_url?: string;
  };
  nft?: {
    slug?: string;
    num?: number;
    title?: string;
    collection_name?: string;
    name?: string;
    model?: string;
    backdrop?: string;
    symbol?: string;
    stars_price?: number;
    telegram_url?: string;
    media_revision_id?: string;
    preview_url?: string;
    animated_url?: string;
    thumb_url?: string;
    is_animated?: boolean;
  };
};

export type OrdersPage = {
  page: number;
  page_size: number;
  total: number;
  items: Order[];
};

const TG_USERNAME_RE = /^[a-zA-Z][a-zA-Z0-9_]{4,31}$/;

export function normalizeTelegramUsername(value: string): string {
  return (value || "").trim().replace(/^@+/, "");
}

export function isValidTelegramUsername(value: string): boolean {
  return TG_USERNAME_RE.test(normalizeTelegramUsername(value));
}

/** @deprecated kept for any leftover callers */
export function isValidTonAddress(_value: string): boolean {
  return false;
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem_${Date.now()}_${Math.random().toString(36).slice(2, 12)}`;
}

/** Human-readable order label, e.g. `№391`. */
export function formatOrderNumber(order: Pick<Order, "number"> | { number?: number | null }): string {
  const n = order.number;
  if (n == null || Number.isNaN(Number(n))) return "№-";
  return `№${n}`;
}

export function orderStatusLabelKey(status: string): string {
  // Safety net: server should already mask frozen → fulfilling.
  if (status === "frozen") return "orderStatus_fulfilling";
  return `orderStatus_${status}`;
}

export function orderRecipient(order: Pick<Order, "recipient" | "destination_address">): string {
  return normalizeTelegramUsername(order.recipient || order.destination_address || "");
}

export function orderQuantity(order: Pick<Order, "quantity" | "amount_crypto">): number {
  if (order.quantity != null) return Number(order.quantity);
  return Math.floor(Number(order.amount_crypto) || 0);
}

/** Pay / success screens are only valid while the order still awaits card payment. */
export function isOrderAwaitingPayment(order: Pick<Order, "status" | "can_pay"> | null | undefined): boolean {
  if (!order) return false;
  return order.status === "pending_payment" && order.can_pay !== false;
}
