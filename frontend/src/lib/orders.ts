export type FiatCurrency = "UZS" | "RUB" | "USD";

export type AmountMode = "crypto" | "fiat";

export type OrderStatus =
  | "quote"
  | "pending_payment"
  | "paid"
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
};

/** Public quote from POST /orders/quote — amounts + expiry only. */
export type Quote = {
  amount_crypto: string;
  amount_fiat: string;
  fiat_currency: FiatCurrency | string;
  expires_at: string;
};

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
  amount_crypto: string;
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
};

export type OrdersPage = {
  page: number;
  page_size: number;
  total: number;
  items: Order[];
};

/** Friendly TON-blockchain (GRAM) bounceable / non-bounceable addresses. */
const TON_ADDRESS_RE = /^(EQ|UQ)[A-Za-z0-9_-]{46}$/;

export function isValidTonAddress(value: string): boolean {
  return TON_ADDRESS_RE.test(value.trim());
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
  if (n == null || Number.isNaN(Number(n))) return "№—";
  return `№${n}`;
}

export function orderStatusLabelKey(status: string): string {
  return `orderStatus_${status}`;
}

/** Pay / success screens are only valid while the order still awaits card payment. */
export function isOrderAwaitingPayment(order: Pick<Order, "status" | "can_pay"> | null | undefined): boolean {
  if (!order) return false;
  return order.status === "pending_payment" && order.can_pay !== false;
}
