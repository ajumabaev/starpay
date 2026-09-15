import { dictionaries, type Locale } from "@/lib/i18n";
import type { OrderPayment } from "@/lib/orders";

export type SubscriptionPlan = {
  code: string;
  title: string;
  description: string;
  discount_percent: string;
  price_uzs: string;
  duration_days: number;
};

export type SubscriptionOrderStatus =
  | "pending_payment"
  | "paid"
  | "cancelled"
  | "expired"
  | string;

export type SubscriptionOrder = {
  id: string;
  number: number;
  status: SubscriptionOrderStatus;
  plan_code: string | null;
  discount_percent: string;
  amount_fiat: string;
  fiat_currency: string;
  duration_days: number;
  paid_at: string | null;
  created_at: string;
  payment: OrderPayment | null;
  risk_review?: boolean;
  meta_safe?: { risk_review?: boolean };
};

export type ActiveSubscription = {
  plan: SubscriptionPlan;
  starts_at: string;
  ends_at: string;
  status: string;
};

export type SubscriptionsMe = {
  active: ActiveSubscription | null;
  pending_order: SubscriptionOrder | null;
};

export type SubscriptionPlansResponse = {
  items: SubscriptionPlan[];
};

export function isSubscriptionAwaitingPayment(
  order: SubscriptionOrder | null | undefined,
): boolean {
  return order?.status === "pending_payment";
}

/** Format plan discount for UI copy ({percent} placeholder). */
export function formatPlanPercent(raw: string | number | null | undefined): string {
  const n = typeof raw === "number" ? raw : Number(raw);
  if (!Number.isFinite(n) || n <= 0) return "0";
  const rounded = Math.round(n * 100) / 100;
  return Number.isInteger(rounded) ? String(rounded) : String(rounded);
}

/** Localized plan title/description by code. Description uses i18n + admin discount %. */
export function localizedPlanCopy(
  locale: Locale,
  plan: Pick<SubscriptionPlan, "code" | "title" | "discount_percent">,
): { title: string; description: string } {
  const t = dictionaries[locale];
  const titleKey = `planTitle_${plan.code}` as keyof typeof t;
  const descKey = `planDesc_${plan.code}` as keyof typeof t;
  const title = typeof t[titleKey] === "string" && t[titleKey] ? String(t[titleKey]) : plan.title;
  const pct = formatPlanPercent(plan.discount_percent);
  const template =
    (typeof t[descKey] === "string" && t[descKey] ? String(t[descKey]) : "") ||
    (typeof t.planDesc_default === "string" ? String(t.planDesc_default) : "");
  const description = template.replace(/\{percent\}/g, pct);
  return { title, description };
}

export function isSubscriptionScopedEvent(
  orderId: string | undefined,
  data: Record<string, unknown>,
): boolean {
  if (!orderId) return true;
  const eventOrderId = data.subscription_order_id;
  if (eventOrderId == null || eventOrderId === "") return true;
  return String(eventOrderId) === orderId;
}
