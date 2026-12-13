import { formatCrypto } from "@/lib/format";

export type InventoryHistoryKind =
  | "deposited"
  | "claimed"
  | "listed"
  | "unlisted"
  | "price_changed"
  | "sold"
  | "bought"
  | "withdrawn"
  | "missing"
  | "credited"
  | "withdraw_started"
  | "withdraw_failed"
  | "redeem_started"
  | "redeemed"
  | "redeem_failed";

export type InventoryHistoryItemType = "nft" | "gift" | "premium";

export type InventoryHistoryAmountTone = "credit" | "debit" | "neutral";

export type InventoryHistoryOpStatus = "completed" | "pending" | "failed";

export type InventoryHistoryEvent = {
  id: string;
  /** Public operation number (same idea as reward ledger entry id). */
  number?: number | null;
  slug: string;
  kind: string;
  item_type?: InventoryHistoryItemType;
  ref_id?: string;
  status?: string;
  payload?: Record<string, unknown>;
  created_at: string;
  title?: string;
  name?: string;
  preview_url?: string;
};

export type InventoryHistoryDetailRow = {
  labelKey: string;
  value: string;
  copyable?: boolean;
};

/** Same op-type labels as balance ledger where kinds overlap. */
const KIND_OPERATION_LABEL: Record<string, string> = {
  sold: "inventoryHistoryKind_sold",
  bought: "balanceOp_purchase",
  withdrawn: "balanceOp_withdraw",
  deposited: "inventoryHistoryKind_deposited",
  claimed: "inventoryHistoryKind_claimed",
  listed: "inventoryHistoryKind_listed",
  unlisted: "inventoryHistoryKind_unlisted",
  price_changed: "inventoryHistoryKind_price_changed",
  missing: "inventoryHistoryKind_missing",
  credited: "inventoryHistoryKind_credited",
  withdraw_started: "inventoryHistoryKind_withdraw_started",
  withdraw_failed: "inventoryHistoryKind_withdraw_failed",
  redeem_started: "inventoryHistoryKind_redeem_started",
  redeemed: "inventoryHistoryKind_redeemed",
  redeem_failed: "inventoryHistoryKind_redeem_failed",
};

export function inventoryHistoryOperationLabelKey(kind: string): string {
  return KIND_OPERATION_LABEL[kind] || `inventoryHistoryKind_${kind}`;
}

/** Value shown as «ID операции» — numeric public number, not the internal UUID. */
export function inventoryHistoryOperationDisplayId(
  event: Pick<InventoryHistoryEvent, "id" | "number">,
): string {
  const n = Number(event.number);
  if (Number.isFinite(n) && n > 0) return String(Math.trunc(n));
  return event.id;
}

/** @deprecated Prefer inventoryHistoryOperationLabelKey */
export function inventoryHistoryKindLabelKey(kind: string): string {
  return inventoryHistoryOperationLabelKey(kind);
}

export function inventoryHistoryAmountTone(kind: string): InventoryHistoryAmountTone | null {
  if (kind === "sold") return "credit";
  if (kind === "bought" || kind === "withdrawn") return "debit";
  if (kind === "listed" || kind === "price_changed") return "neutral";
  return null;
}

export function inventoryHistoryOpStatus(
  event: Pick<InventoryHistoryEvent, "kind" | "status" | "payload">,
): InventoryHistoryOpStatus {
  const raw = String(event.status || event.payload?.status || "")
    .trim()
    .toLowerCase();
  if (raw === "failed") return "failed";
  if (raw === "pending" || raw === "submitting") return "pending";
  if (raw === "completed" || raw === "succeeded") return "completed";
  // Legacy: missing events before status was stored.
  if (event.kind === "missing" || event.kind === "withdraw_failed" || event.kind === "redeem_failed") {
    return "failed";
  }
  if (event.kind === "withdraw_started" || event.kind === "redeem_started") return "pending";
  return "completed";
}

export function inventoryHistoryIsFailed(
  event: Pick<InventoryHistoryEvent, "kind" | "status" | "payload">,
): boolean {
  return inventoryHistoryOpStatus(event) === "failed";
}

export function inventoryHistoryStatusLabelKey(status: InventoryHistoryOpStatus): string {
  return `balanceOpStatus_${status}`;
}

export function inventoryHistoryPriceStars(event: Pick<InventoryHistoryEvent, "kind" | "payload">): number | null {
  const payload = event.payload || {};
  const read = (key: string) => {
    const value = Number(payload[key]);
    return Number.isFinite(value) && value > 0 ? value : null;
  };

  if (event.kind === "price_changed") {
    return read("new_price_stars") ?? read("price_stars");
  }
  // Any op can carry a stars amount (incl. failed) — don't drop it by status/kind.
  return read("price_stars") ?? read("new_price_stars");
}

export function formatInventoryHistoryAmountText(
  amount: number,
  tone: InventoryHistoryAmountTone,
  starsUnit: string,
): string {
  const value = formatCrypto(String(amount));
  const withUnit = `${value} ${starsUnit}`.trim();
  if (tone === "credit") return `+${withUnit}`;
  if (tone === "debit") return `−${withUnit}`;
  return withUnit;
}

export function formatInventoryHistorySheetAmount(amount: number, starsUnit: string): string {
  return `${formatCrypto(String(amount))} ${starsUnit}`.trim();
}

export function inventoryHistoryAmountClassName(tone: InventoryHistoryAmountTone): string {
  if (tone === "credit") return "text-emerald-500";
  if (tone === "debit") return "text-destructive";
  return "text-foreground";
}

export function inventoryHistoryDetailRows(event: InventoryHistoryEvent): InventoryHistoryDetailRow[] {
  const rows: InventoryHistoryDetailRow[] = [];
  const payload = event.payload || {};
  const push = (labelKey: string, value: unknown, copyable = false) => {
    const text = String(value ?? "").trim();
    if (!text) return;
    rows.push({ labelKey, value: text, ...(copyable ? { copyable: true } : {}) });
  };

  const orderRef =
    payload.order_number != null && String(payload.order_number).trim() !== ""
      ? payload.order_number
      : payload.order_id;
  push("orderId", orderRef, true);
  push("balanceOpDetail_item", event.name || event.title || event.slug);
  if (event.item_type === "premium") {
    const months = Number(event.payload?.premium_months);
    if (Number.isFinite(months) && months > 0) {
      push("inventoryHistoryPremiumMonths", String(months));
    }
  }

  const formatPrice = (value: unknown) => {
    const amount = Number(value);
    if (!Number.isFinite(amount) || amount <= 0) return "";
    return formatCrypto(String(amount));
  };

  if (event.kind === "price_changed") {
    push("inventoryHistoryOldPrice", formatPrice(payload.old_price_stars));
    push("inventoryHistoryNewPrice", formatPrice(payload.new_price_stars));
  }

  return rows;
}
