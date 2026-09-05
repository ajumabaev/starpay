import type { PublicConfig } from "@/components/auth-provider";

export const PAYMENT_METHOD_IDS = [
  "p2p_uz",
  "click",
  "payme",
] as const;

export type PaymentMethodId = (typeof PAYMENT_METHOD_IDS)[number];

export type PaymentMethodAvailability = {
  id: PaymentMethodId;
  available: boolean;
  /** Toggle on but last real inPAY call failed — faded, still tappable. */
  degraded: boolean;
  /** Checkout surcharge %% on top of book amount (string decimal). */
  feePercent: number;
};

export type PaymentSheetTarget = {
  kind: "order" | "subscription" | "topup";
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
      fromConfig.map((m) => {
        const feeRaw = Number((m as { fee_percent?: string | number }).fee_percent ?? 0);
        return [
          m.id,
          {
            available: Boolean(m.available),
            degraded: Boolean((m as { degraded?: boolean }).degraded),
            feePercent: Number.isFinite(feeRaw) && feeRaw > 0 ? feeRaw : 0,
          },
        ] as const;
      }),
    );
    return PAYMENT_METHOD_IDS.map((id) => {
      const row = byId.get(id);
      return {
        id,
        available: row?.available ?? false,
        degraded: row?.degraded ?? false,
        feePercent: row?.feePercent ?? 0,
      };
    });
  }
  // Fallback before config loads: only P2P assumed available.
  return PAYMENT_METHOD_IDS.map((id) => ({
    id,
    available: id === "p2p_uz",
    degraded: false,
    feePercent: 0,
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

/** Book amount + fee on top (ceil to whole UZS when currency is UZS). */
export function chargeWithFee(bookAmount: string | number, feePercent: number): number {
  const book = Number(bookAmount);
  if (!Number.isFinite(book) || book <= 0) return 0;
  const pct = Number.isFinite(feePercent) && feePercent > 0 ? feePercent : 0;
  if (pct <= 0) return book;
  return Math.ceil((book * (100 + pct)) / 100);
}
