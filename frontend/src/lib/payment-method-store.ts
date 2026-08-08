"use client";

/**
 * Global payment-method sheet target — opened from Pay CTAs across the app.
 */

import type { PaymentSheetTarget } from "@/lib/payment-methods";

type Listener = () => void;

let target: PaymentSheetTarget | null = null;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

export function subscribePaymentMethodSheet(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getPaymentMethodSheetTarget(): PaymentSheetTarget | null {
  return target;
}

export function openPaymentMethodSheet(next: PaymentSheetTarget): void {
  target = next;
  emit();
}

export function closePaymentMethodSheet(): void {
  if (!target) return;
  target = null;
  emit();
}
