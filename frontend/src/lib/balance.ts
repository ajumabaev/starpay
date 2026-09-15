import { apiFetch } from "@/lib/api";
import { fetchQueryCache } from "@/lib/query-cache";
import { balanceTopupQuoteCacheKey } from "@/lib/quote-cache";
import { newIdempotencyKey } from "@/lib/orders";

export type RewardLedgerEntry = {
  id: number;
  entry_type: "credit" | "debit" | string;
  asset_symbol: string;
  amount: string;
  reason: string;
  created_at: string;
  status?: "completed" | "pending" | "failed" | "submitting" | string;
  failure_code?: string | null;
  failure_reason?: string | null;
  detail?: string | null;
  metadata?: Record<string, unknown>;
};

export type RewardLedgerPage = {
  page: number;
  page_size: number;
  total: number;
  items: RewardLedgerEntry[];
};

export type BalanceTopupQuote = {
  quantity: number;
  asset_symbol: string;
  fiat_currency: string;
  amount_fiat: string;
  amount_usdt_charged: string;
  min_quantity: number;
  max_quantity: number;
};

export type BalanceTopupOperation = {
  id: string;
  number: number;
  op_type: string;
  status: string;
  asset_symbol: string;
  amount: string;
  quantity: number;
  fiat_currency: string;
  amount_fiat: string;
  created_at: string;
  completed_at?: string | null;
  can_pay: boolean;
  can_cancel?: boolean;
  /** ISO timestamp — drives silent client refetch; never shown in UI. */
  payment_expires_at?: string | null;
  payment: {
    amount_to_pay: string;
    fiat_currency: string;
    card: {
      number: string;
      holder_name: string;
      last4: string;
    } | null;
  } | null;
  risk_review?: boolean;
  meta_safe?: { risk_review?: boolean };
};

export function fetchRewardLedger(opts: {
  page: number;
  pageSize?: number;
  entryType?: "" | "credit" | "debit";
}) {
  const pageSize = opts.pageSize ?? 20;
  const params = new URLSearchParams({
    page: String(opts.page),
    page_size: String(pageSize),
  });
  if (opts.entryType) params.set("entry_type", opts.entryType);
  return apiFetch<RewardLedgerPage>(`/rewards/ledger?${params.toString()}`);
}

export function fetchBalanceTopupQuote(quantity: number) {
  return apiFetch<BalanceTopupQuote>(`/balance/topup/quote?quantity=${quantity}`);
}

export function fetchBalanceTopupQuoteCached(
  quantity: number,
  configVersion?: number | null,
) {
  return fetchQueryCache(balanceTopupQuoteCacheKey(quantity, configVersion), () =>
    fetchBalanceTopupQuote(quantity),
  );
}

export function createBalanceTopup(quantity: number, idempotencyKey?: string) {
  return apiFetch<BalanceTopupOperation>("/balance/topup", {
    method: "POST",
    body: JSON.stringify({
      quantity,
      idempotency_key: idempotencyKey || newIdempotencyKey(),
    }),
  });
}

export function fetchBalanceTopup(id: string) {
  return apiFetch<BalanceTopupOperation>(`/balance/topup/${id}`);
}

export function cancelBalanceTopup(id: string) {
  return apiFetch<BalanceTopupOperation>(`/balance/topup/${id}/cancel`, { method: "POST" });
}
