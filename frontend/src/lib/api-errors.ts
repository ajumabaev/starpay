import { ClientApiError } from "@/lib/api";
import { formatCrypto } from "@/lib/format";
import { giveawayTicketNoun } from "@/lib/giveaways";
import { dictionaries, type Locale } from "@/lib/i18n";
import { showToast } from "@/lib/toast-store";

/** API / fulfill errors where the user should contact support. */
const SUPPORT_ERROR_CODES = new Set([
  "INSUFFICIENT_TREASURY",
  "REWARD_BALANCE_FROZEN",
  "NFT_INVENTORY_FROZEN",
  "NFT_FROZEN",
  "COST_EXCEEDED",
  "SWAP_EXECUTOR_UNAVAILABLE",
  "TREASURY_NOT_CONFIGURED",
  "FULFILLMENT_FAILED",
  "PAYMENT_CARD_UNAVAILABLE",
  "PAYMENT_CAPACITY",
  "INTERNAL_ERROR",
  "REQUEST_FAILED",
  "REWARD_WITHDRAW_FAILED",
  "REWARD_WITHDRAW_DISABLED",
  "GIFT_ACCOUNT_NOT_READY",
  "GIFT_ACCOUNT_UNAUTHORIZED",
  "GIFT_SEND_FAILED",
  "GIFT_RECIPIENT_DISALLOWED",
  "GIFT_STARS_TOPUP_TIMEOUT",
  "GIFT_USERNAME_MISSING",
  "NFT_SEND_FAILED",
  "NFT_FLOOD_WAIT",
  "NFT_SNAPSHOT_INVALID",
]);

export function isNotFoundError(error: unknown): boolean {
  if (!(error instanceof ClientApiError)) return false;
  if (error.status === 404) return true;
  return error.code === "NOT_FOUND" || error.code.endsWith("_NOT_FOUND");
}

/** Map API/network error codes to localized client-facing copy. Never show raw server English. */
export function localizeApiError(error: unknown, locale: Locale): string {
  const t = dictionaries[locale];
  if (!(error instanceof ClientApiError)) {
    return t.actionFailed;
  }
  const keyed = t[`err_${error.code}` as keyof typeof t];
  if (typeof keyed === "string" && keyed) return keyed;
  return t.actionFailed;
}

function withSupportHint(message: string, locale: Locale): string {
  const t = dictionaries[locale];
  if (message.includes(t.contactSupportHint)) return message;
  return `${message} ${t.contactSupportHint}`;
}

export function showApiErrorToast(error: unknown, locale: Locale) {
  const t = dictionaries[locale];
  const code = error instanceof ClientApiError ? error.code : undefined;
  if (code === "RISK_REVIEW") {
    showRiskReviewToast(locale, "generic");
    return;
  }
  if (code === "ACCOUNT_FROZEN") {
    const message =
      typeof t.err_ACCOUNT_FROZEN === "string" && t.err_ACCOUNT_FROZEN
        ? t.err_ACCOUNT_FROZEN
        : t.riskReviewToastGeneric;
    showToast(message, "info", 4500, "account-frozen", false);
    return;
  }
  const keyed =
    code && typeof t[`err_${code}` as keyof typeof t] === "string"
      ? (t[`err_${code}` as keyof typeof t] as string)
      : "";

  // 404s usually redirect home — but still toast known business codes
  // (e.g. GIFT_UNAVAILABLE on buy after a gift was delisted).
  if (isNotFoundError(error) && !keyed) return;

  let message = keyed || localizeApiError(error, locale);
  if (!code || SUPPORT_ERROR_CODES.has(code) || message === t.actionFailed) {
    message = withSupportHint(message, locale);
  }
  showToast(message, "error", 4500, `error:${code || "x"}:${message}`, false);
}

/** Toast when an order becomes `failed` (fulfill / treasury / market). */
export function showOrderFailedToast(
  locale: Locale,
  opts?: { code?: string | null; orderId?: string | null },
) {
  const t = dictionaries[locale];
  // Keep one generic client message — do not leak internal failure codes here.
  void opts?.code;
  const message = t.orderFailedToast;
  const dedupeKey = `order-status:failed:${opts?.orderId || "x"}`;
  showToast(message, "error", 5500, dedupeKey, false);
}

type OrderStatusToastKind = "success" | "info" | "warning" | "error";

const ORDER_STATUS_TOAST: Record<
  string,
  { key: string; type: OrderStatusToastKind; duration: number } | null
> = {
  quote: null,
  pending_payment: null,
  paid: null,
  fulfilling: null,
  swapping: null,
  sending: null,
  completed: { key: "orderToast_completed", type: "success", duration: 4000 },
  // Auto-cancel (e.g. superseded by a new order) must stay silent — user cancel toasts separately.
  cancelled: null,
  expired: { key: "orderToast_expired", type: "warning", duration: 3500 },
  failed: null,
};

/**
 * Client-side toast for an SSE `order.status_changed` payload.
 * SSE only delivers the event — the frontend decides whether/how to toast.
 */
export function showOrderStatusToast(
  locale: Locale,
  opts: {
    status: string;
    orderId?: string | null;
    failureCode?: string | null;
    reason?: string | null;
    riskReview?: boolean;
  },
) {
  const status = (opts.status || "").trim().toLowerCase();
  if (!status) return;

  // Risk review / freeze mask as processing — no toast, UI status only.
  if (opts.riskReview || status === "frozen") return;

  if (status === "failed") {
    showOrderFailedToast(locale, { code: opts.failureCode, orderId: opts.orderId });
    return;
  }

  if (status === "cancelled" && opts.reason === "nft_unavailable") {
    const message = dictionaries[locale].orderToast_nftUnavailable;
    showToast(
      message,
      "warning",
      4500,
      `order-status:cancelled:nft-unavailable:${opts.orderId || "x"}`,
      false,
    );
    return;
  }

  const spec = ORDER_STATUS_TOAST[status];
  if (!spec) return;

  const t = dictionaries[locale];
  const message = t[spec.key as keyof typeof t];
  if (typeof message !== "string" || !message) return;

  showToast(
    message,
    spec.type,
    spec.duration,
    `order-status:${status}:${opts.orderId || "x"}`,
    false,
  );
}

/** Client toast for SSE `giveaway.tickets_credited` (call after order-toast gap). */
export function showGiveawayEnterToast(
  locale: Locale,
  opts: { tickets: number; idempotent?: boolean },
) {
  const t = dictionaries[locale];
  const count = Math.max(0, Math.floor(Number(opts.tickets) || 0));
  if (opts.idempotent) {
    const message = t.giveawaysEnterToastIdempotent;
    if (!message) return;
    showToast(message, "success", 3200, `giveaway-enter:idempotent:${count}`, false);
    return;
  }
  const ticketsWord = giveawayTicketNoun(locale, count);
  const template = t.giveawaysEnterToastSuccess;
  if (!template) return;
  const message = template
    .replaceAll("{count}", String(count))
    .replaceAll("{tickets}", ticketsWord || "");
  showToast(message, "success", 3600, `giveaway-enter:${count}:${Date.now()}`, false);
}

export function showGiveawayTicketsToast(
  locale: Locale,
  opts: { tickets: number; orderId?: string | null },
) {
  const count = Math.max(0, Math.floor(Number(opts.tickets) || 0));
  if (count <= 0) return;
  const t = dictionaries[locale];
  const template =
    count === 1
      ? t.giveawayTicketsToast || t.giveawayTicketsToast_plural
      : t.giveawayTicketsToast_plural || t.giveawayTicketsToast;
  if (!template) return;
  const message = template.replaceAll("{count}", String(count));
  showToast(
    message,
    "success",
    4200,
    `giveaway-tickets:${opts.orderId || "x"}:${count}`,
    false,
  );
}

/**
 * Client-side toast for an SSE `crypto.operation_status_changed` payload.
 * Only final statuses toast — pending/submitting stay silent.
 */
export function showWithdrawStatusToast(
  locale: Locale,
  opts: {
    status: string;
    operationId?: string | null;
    failureCode?: string | null;
    riskReview?: boolean;
  },
) {
  const status = (opts.status || "").trim().toLowerCase();
  if (!status) return;

  // Risk review / freeze mask as processing — no toast, UI status only.
  if (opts.riskReview || status === "frozen") return;

  const t = dictionaries[locale];
  const dedupeBase = `withdraw-status:${status}:${opts.operationId || "x"}`;

  if (status === "completed") {
    showToast(t.withdrawToast_completed, "success", 4000, dedupeBase, false);
    return;
  }

  if (status === "failed") {
    const keyed =
      opts.failureCode && typeof t[`err_${opts.failureCode}` as keyof typeof t] === "string"
        ? (t[`err_${opts.failureCode}` as keyof typeof t] as string)
        : t.withdrawToast_failed;
    showToast(withSupportHint(keyed || t.withdrawToast_failed, locale), "error", 5500, dedupeBase, false);
  }
}

export function hasRiskReviewFlag(payload: unknown): boolean {
  if (!payload || typeof payload !== "object") return false;
  const row = payload as {
    risk_review?: unknown;
    meta_safe?: { risk_review?: unknown };
  };
  return Boolean(row.risk_review || row.meta_safe?.risk_review);
}

export function showRiskReviewToast(
  locale: Locale,
  kind: "order" | "topup" | "withdraw" | "generic" = "generic",
  subjectId?: string | null,
) {
  const t = dictionaries[locale];
  const message =
    kind === "order"
      ? t.riskReviewToast
      : kind === "topup"
        ? t.riskReviewToastTopup
        : kind === "withdraw"
          ? t.riskReviewToastWithdraw
          : t.riskReviewToastGeneric;
  showToast(
    message,
    "info",
    4500,
    `risk-review:${kind}:${subjectId || "x"}`,
    false,
  );
}

/**
 * Client-side toast for an SSE `reward.claimed` payload.
 * Backend only emits structured amounts — the frontend decides copy / whether to toast.
 */
export function showRewardClaimedToast(
  locale: Locale,
  opts: { amount?: string | number | null; count?: number | null },
) {
  const amountNum = Number(opts.amount ?? 0);
  if (!Number.isFinite(amountNum) || amountNum <= 0) return;

  const count = Math.max(1, Number(opts.count) || 1);
  const amount = formatCrypto(amountNum);
  const t = dictionaries[locale];
  const message =
    count > 1
      ? t.rewardClaimedMany.replace("{amount}", amount).replace("{count}", String(count))
      : t.rewardClaimed.replace("{amount}", amount);

  showToast(message, "success", 2600, `reward-claimed:${amount}:${count}`, false);
}

/** Auto-credited referral bonuses (no claim button). */
const AUTO_CREDIT_REASONS = new Set(["referral_invitee_stage", "referral_referrer"]);

export function showRewardAutoCreditToast(
  locale: Locale,
  opts: { amount?: string | number | null; entryType?: string | null; reason?: string | null },
) {
  if (String(opts.entryType || "") !== "credit") return;
  if (!AUTO_CREDIT_REASONS.has(String(opts.reason || ""))) return;
  showRewardClaimedToast(locale, { amount: opts.amount, count: 1 });
}
