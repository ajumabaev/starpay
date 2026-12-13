import type { RewardLedgerEntry } from "@/lib/balance";
import { appCurrencyFromString, getFiatShortLabel } from "@/lib/currency-labels";
import { formatCrypto, formatFiat } from "@/lib/format";
import type { Locale } from "@/lib/i18n";

export type LedgerCategory =
  | "topup"
  | "withdraw"
  | "refund"
  | "reward"
  | "sale"
  | "purchase"
  | "adjustment";

export type LedgerAmountTone = "credit" | "debit" | "neutral";

export type LedgerOpStatus = "completed" | "pending" | "failed";

const REWARD_REASONS = new Set(["claim", "referral_referrer", "referral_invitee_stage"]);

const PURCHASE_REASONS = new Set(["order_payment", "order_stars", "order_premium", "order_gift", "order_nft"]);

export function ledgerCategory(reason: string): LedgerCategory {
  if (reason === "balance_topup") return "topup";
  if (reason === "reward_withdraw") return "withdraw";
  if (reason === "reward_withdraw_refund") return "refund";
  if (reason === "nft_sale") return "sale";
  if (reason === "nft_withdraw_fee") return "purchase";
  if (reason === "nft_withdraw_fee_refund") return "refund";
  if (PURCHASE_REASONS.has(reason)) return "purchase";
  if (reason === "admin_adjust") return "adjustment";
  if (REWARD_REASONS.has(reason)) return "reward";
  return "adjustment";
}

export function ledgerCategoryLabelKey(category: LedgerCategory): string {
  return `balanceOp_${category}`;
}

export function ledgerAmountTone(entry: Pick<RewardLedgerEntry, "entry_type" | "reason">): LedgerAmountTone {
  if (entry.reason === "admin_adjust") return "neutral";
  if (entry.entry_type === "credit") return "credit";
  if (entry.entry_type === "debit") return "debit";
  return "neutral";
}

export function formatLedgerAmountText(amount: string, tone: LedgerAmountTone): string {
  if (tone === "credit") return `+${amount}`;
  if (tone === "debit") return `−${amount}`;
  return amount;
}

export function ledgerStarsPrefix(tone: LedgerAmountTone): "" | "+" | "−" {
  if (tone === "credit") return "+";
  if (tone === "debit") return "−";
  return "";
}

export function ledgerAmountClassName(tone: LedgerAmountTone): string {
  if (tone === "credit") return "text-emerald-500";
  if (tone === "debit") return "text-destructive";
  return "text-foreground";
}

export function ledgerEntryStatus(entry: RewardLedgerEntry): LedgerOpStatus {
  const status = (entry.status || "completed").toLowerCase();
  if (status === "frozen") return "pending";
  if (status === "failed") return "failed";
  if (status === "pending" || status === "submitting") return "pending";
  return "completed";
}

export function ledgerIsFailed(entry: RewardLedgerEntry): boolean {
  return ledgerEntryStatus(entry) === "failed";
}

export function ledgerStatusLabelKey(status: LedgerOpStatus): string {
  return `balanceOpStatus_${status}`;
}

const TYPE_CATEGORIES = new Set<LedgerCategory>(["reward", "purchase", "sale", "refund"]);

export function ledgerOperationTypeLabelKey(entry: RewardLedgerEntry): string | null {
  const category = ledgerCategory(entry.reason);
  if (!TYPE_CATEGORIES.has(category)) return null;

  const reason = entry.reason;
  const meta = entry.metadata || {};

  if (category === "reward") {
    if (reason === "referral_referrer") return "balanceOpType_referral";
    if (reason === "referral_invitee_stage") return "balanceOpType_invite";
    if (reason === "claim") {
      if (metaString(meta, "task_code")) return "balanceOpType_task";
      return "balanceOpType_bonus";
    }
    return null;
  }

  if (category === "purchase") {
    if (reason === "order_stars") return null;
    if (reason === "order_premium") return "balanceOpType_premium";
    if (reason === "order_gift") return "balanceOpType_gift";
    if (reason === "order_nft") return "balanceOpType_nft";
    if (reason === "nft_withdraw_fee") return "balanceOpType_nft";
    const product = `${metaString(meta, "product_type")} ${metaString(meta, "product")}`.toLowerCase();
    if (product.includes("nft")) return "balanceOpType_nft";
    if (product.includes("premium")) return "balanceOpType_premium";
    if (product.includes("gift")) return "balanceOpType_gift";
    return null;
  }

  if (category === "sale") return "balanceOpType_nft";

  if (category === "refund") {
    if (reason === "reward_withdraw_refund") return "balanceOpType_withdraw";
    if (reason === "nft_withdraw_fee_refund") return "balanceOpType_nft";
    return null;
  }

  return null;
}

export type LedgerDetailRow = {
  labelKey: string;
  value: string;
  copyable?: boolean;
};

function metaString(meta: Record<string, unknown>, key: string): string {
  return String(meta[key] ?? "").trim();
}

function hasDetailRow(rows: LedgerDetailRow[], labelKey: string): boolean {
  return rows.some((row) => row.labelKey === labelKey);
}

function appendDetailRow(
  rows: LedgerDetailRow[],
  labelKey: string,
  value: unknown,
  copyable = false,
) {
  const text = String(value ?? "").trim();
  if (!text || hasDetailRow(rows, labelKey)) return;
  rows.push({ labelKey, value: text, ...(copyable ? { copyable: true } : {}) });
}

function parseLegacyDetail(
  detail: string,
  category: LedgerCategory,
  rows: LedgerDetailRow[],
  entry: RewardLedgerEntry,
) {
  const text = detail.trim();
  if (!text) return;

  if (text.startsWith("@")) {
    appendDetailRow(rows, "recipient", text.replace(/^@/, ""));
    return;
  }

  const orderMatch = text.match(/Order\s*#(\d+)/i);
  if (orderMatch) {
    appendDetailRow(rows, "orderId", orderMatch[1], true);
    const parts = text.split("·").map((part) => part.trim()).filter(Boolean);
    if (parts.length > 1 && category === "purchase") {
      const typeKey = ledgerOperationTypeLabelKey(entry);
      if (typeKey === "balanceOpType_nft") {
        appendDetailRow(rows, "balanceOpDetail_item", parts.slice(1).join(" · "));
      }
    }
    return;
  }

  if (category === "sale" || (category === "purchase" && ledgerOperationTypeLabelKey(entry) === "balanceOpType_nft")) {
    appendDetailRow(rows, "balanceOpDetail_item", text);
  }
}

export function ledgerDetailRows(entry: RewardLedgerEntry, locale?: Locale): LedgerDetailRow[] {
  const meta = entry.metadata || {};
  const category = ledgerCategory(entry.reason);

  if (category === "reward") return [];

  const rows: LedgerDetailRow[] = [];

  appendDetailRow(rows, "orderId", meta.order_number ?? meta.order_id, true);

  if (category === "withdraw" || category === "refund") {
    const recipient = String(meta.destination_address ?? meta.recipient ?? "").replace(/^@/, "").trim();
    appendDetailRow(rows, "recipient", recipient);
  }

  if (category === "topup") {
    const fiat = metaString(meta, "amount_fiat");
    if (fiat) {
      const currencyCode = metaString(meta, "fiat_currency") || "UZS";
      const currencyId = appCurrencyFromString(currencyCode);
      const suffix = locale ? getFiatShortLabel(locale, currencyCode) : currencyCode;
      appendDetailRow(rows, "balanceOpDetail_payment", `${formatFiat(fiat, currencyId)} ${suffix}`);
    }
  }

  if (category === "purchase") {
    const typeKey = ledgerOperationTypeLabelKey(entry);
    if (typeKey === "balanceOpType_nft") {
      appendDetailRow(
        rows,
        "balanceOpDetail_item",
        meta.slug ?? meta.item_name ?? meta.nft_name ?? meta.product,
      );
    } else if (typeKey === "balanceOpType_premium") {
      appendDetailRow(rows, "period", meta.quantity ?? meta.months ?? meta.premium_months);
    }
  }

  if (category === "sale") {
    appendDetailRow(rows, "balanceOpDetail_item", meta.slug ?? meta.item_name ?? meta.nft_name);
  }

  if (category === "adjustment") {
    appendDetailRow(rows, "balanceOpDetail_note", meta.note);
  }

  const legacyDetail = (entry.detail || "").trim();
  if (legacyDetail) parseLegacyDetail(legacyDetail, category, rows, entry);

  return sortLedgerDetailRows(rows);
}

const DETAIL_ROW_ORDER: Record<string, number> = {
  orderId: 0,
};

function sortLedgerDetailRows(rows: LedgerDetailRow[]): LedgerDetailRow[] {
  return [...rows].sort(
    (a, b) => (DETAIL_ROW_ORDER[a.labelKey] ?? 99) - (DETAIL_ROW_ORDER[b.labelKey] ?? 99),
  );
}

export function formatLedgerSheetAmount(entry: Pick<RewardLedgerEntry, "amount" | "asset_symbol">): string {
  const amount = formatCrypto(entry.amount);
  const symbol = (entry.asset_symbol || "STARS").toUpperCase();
  if (symbol === "STARS") return amount;
  return `${amount} ${symbol}`;
}

/** @deprecated Use ledgerDetailRows — kept for callers that need a single fallback string. */
export function ledgerDetailText(entry: RewardLedgerEntry): string {
  const detail = (entry.detail || "").trim();
  if (detail) return detail;
  const meta = entry.metadata || {};
  const fromMeta = String(meta.destination_address || meta.recipient || meta.order_number || "").trim();
  return fromMeta;
}
