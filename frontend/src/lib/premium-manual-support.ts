import { orderQuantity, type Order } from "@/lib/orders";

const SKIP_SUPPORT_STATUSES = new Set(["pending_payment", "quote", "cancelled", "expired", "failed"]);

export function isManualPremiumShopOrder(
  order: Pick<Order, "asset" | "product_type" | "quantity" | "amount_crypto"> | null | undefined,
): boolean {
  if (!order) return false;
  const product = String(order.product_type || order.asset || "")
    .trim()
    .toUpperCase();
  return product === "PREMIUM" && orderQuantity(order) === 1;
}

export function premiumManualSupportUrl(supportUrl: string | null | undefined, text: string): string | null {
  const raw = (supportUrl || "").trim();
  if (!raw) return null;
  try {
    const withProto = raw.includes("://") ? raw : `https://${raw}`;
    const parsed = new URL(withProto);
    const host = parsed.hostname.replace(/^www\./, "").toLowerCase();
    if (host !== "t.me" && host !== "telegram.me" && host !== "telegram.dog") return null;
    const username = parsed.pathname.replace(/^\/+/, "").split("/")[0]?.replace(/^@/, "") || "";
    if (!username) return null;
    return `https://t.me/${username}?text=${encodeURIComponent(text)}`;
  } catch {
    return null;
  }
}

export type PremiumSupportOpen = "skip" | "wait" | "telegram" | "leave";

function supportOpenedKey(orderId: string): string {
  return `starpay-premium1-support:${orderId}`;
}

function alreadyOpened(orderId: string): boolean {
  try {
    return sessionStorage.getItem(supportOpenedKey(orderId)) === "1";
  } catch {
    return false;
  }
}

function markOpened(orderId: string): void {
  try {
    sessionStorage.setItem(supportOpenedKey(orderId), "1");
  } catch {
    /* private mode */
  }
}

function openInsideTelegram(url: string): boolean {
  const tg = typeof window !== "undefined" ? window.Telegram?.WebApp : undefined;
  if (tg?.openTelegramLink && /(?:^|\.)t\.me\//i.test(url)) {
    try {
      tg.openTelegramLink(url);
      return true;
    } catch {
      /* fall through */
    }
  }
  if (tg?.openLink) {
    try {
      tg.openLink(url);
      return true;
    } catch {
      /* fall through */
    }
  }
  return false;
}

/** User tap on the orders list. Always opens support; does not use the one-shot pay redirect mark. */
export function openPremiumManualSupportNow(opts: {
  order: Order;
  supportUrl?: string | null;
  textTemplate: string;
}): boolean {
  const { order, supportUrl, textTemplate } = opts;
  if (!isManualPremiumShopOrder(order)) return false;
  const text = textTemplate.replace("{n}", String(order.number ?? order.id));
  const url = premiumManualSupportUrl(supportUrl, text);
  if (!url) return false;
  if (openInsideTelegram(url)) return true;
  window.location.assign(url);
  return true;
}

/** Open support only after a real t.me URL exists. Does not mark the attempt if the URL is missing. */
export function openPremiumManualSupport(opts: {
  order: Order;
  supportUrl?: string | null;
  textTemplate: string;
}): PremiumSupportOpen {
  const { order, supportUrl, textTemplate } = opts;
  if (!isManualPremiumShopOrder(order)) return "skip";
  if (SKIP_SUPPORT_STATUSES.has(String(order.status))) return "skip";
  if (alreadyOpened(order.id)) return "skip";
  const text = textTemplate.replace("{n}", String(order.number ?? order.id));
  const url = premiumManualSupportUrl(supportUrl, text);
  if (!url) return "wait";
  if (openInsideTelegram(url)) {
    markOpened(order.id);
    return "telegram";
  }
  markOpened(order.id);
  window.location.assign(url);
  return "leave";
}
