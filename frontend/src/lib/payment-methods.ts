import type { PublicConfig } from "@/components/auth-provider";

export const PAYMENT_METHOD_IDS = [
  "p2p_uz",
  "click",
  "payme",
  "whop_card",
  "prime_rub",
] as const;

export type PaymentMethodId = (typeof PAYMENT_METHOD_IDS)[number];

export type PaymentMethodAvailability = {
  id: PaymentMethodId;
  available: boolean;
};

export type PaymentSheetTarget = {
  kind: "order" | "subscription";
  id: string;
  amount: string;
  currency: string;
  /** Existing P2P pay page path (locale-stripped). */
  payPath: string;
};

export function resolvePaymentMethods(
  config: PublicConfig | null | undefined,
): PaymentMethodAvailability[] {
  const fromConfig = config?.payment_methods;
  if (Array.isArray(fromConfig) && fromConfig.length > 0) {
    const byId = new Map(
      fromConfig.map((m) => [m.id, Boolean(m.available)] as const),
    );
    return PAYMENT_METHOD_IDS.map((id) => ({
      id,
      available: byId.get(id) ?? false,
    }));
  }
  // Fallback before config loads: only P2P assumed available.
  return PAYMENT_METHOD_IDS.map((id) => ({
    id,
    available: id === "p2p_uz",
  }));
}

export function isPaymentMethodId(value: string | null | undefined): value is PaymentMethodId {
  return PAYMENT_METHOD_IDS.includes(value as PaymentMethodId);
}

/** Skip the sheet when the only available method is local P2P card pay. */
export function shouldSkipPaymentMethodSheet(
  methods: PaymentMethodAvailability[],
): boolean {
  const available = methods.filter((m) => m.available);
  return available.length === 1 && available[0]!.id === "p2p_uz";
}
