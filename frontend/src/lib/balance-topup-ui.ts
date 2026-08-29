import type { BalanceTopupOperation } from "@/lib/balance";

export function isBalanceTopupAwaitingPayment(
  op: BalanceTopupOperation | null | undefined,
): boolean {
  return Boolean(op && op.status === "pending" && op.can_pay);
}

export function balanceTopupPaymentExpiresAt(
  op: BalanceTopupOperation | null | undefined,
): string | null {
  if (!op?.payment_expires_at) return null;
  return op.payment_expires_at;
}
