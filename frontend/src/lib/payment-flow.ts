"use client";

import { apiFetch } from "@/lib/api";
import { openPaymentMethodSheet } from "@/lib/payment-method-store";
import {
  shouldSkipPaymentMethodSheet,
  type PaymentMethodAvailability,
  type PaymentSheetTarget,
} from "@/lib/payment-methods";

type CheckoutResponse = { pay_url?: string; mode?: string; payment_id?: string };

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

  const path =
    target.kind === "order"
      ? `/orders/${target.id}/checkout`
      : `/subscriptions/orders/${target.id}/checkout`;
  await apiFetch<CheckoutResponse>(path, {
    method: "POST",
    body: JSON.stringify({ method: "p2p_uz" }),
  });
  push(target.payPath);
  return "direct";
}
