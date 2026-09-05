"use client";

import { apiFetch } from "@/lib/api";
import { openPaymentMethodSheet } from "@/lib/payment-method-store";
import {
  shouldSkipPaymentMethodSheet,
  type PaymentMethodAvailability,
  type PaymentSheetTarget,
} from "@/lib/payment-methods";

type CheckoutResponse = { pay_url?: string; mode?: string; payment_id?: string };

function checkoutPath(target: PaymentSheetTarget): string {
  if (target.kind === "order") return `/orders/${target.id}/checkout`;
  if (target.kind === "subscription") return `/subscriptions/orders/${target.id}/checkout`;
  return `/balance/topup/${target.id}/checkout`;
}

/**
 * Open the payment-method sheet, or go straight to P2P pay when that is the only option.
 */
export async function startPayFlow(
  target: PaymentSheetTarget,
  methods: PaymentMethodAvailability[],
  push: (path: string) => void,
): Promise<"sheet" | "direct"> {
  if (!shouldSkipPaymentMethodSheet(methods)) {
    openPaymentMethodSheet(target);
    return "sheet";
  }

  await apiFetch<CheckoutResponse>(checkoutPath(target), {
    method: "POST",
    body: JSON.stringify({ method: "p2p_uz" }),
  });
  push(target.payPath);
  return "direct";
}
