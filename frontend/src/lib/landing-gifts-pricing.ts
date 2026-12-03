import { apiFetch } from "@/lib/api";
import type { TelegramGift } from "@/lib/gifts";
import type { Locale } from "@/lib/i18n";

export type LandingGiftsPricingPayload = {
  items: TelegramGift[];
};

const SESSION_PREFIX = "landing:gifts-pricing";

function sessionKey(locale: Locale): string {
  return `${SESSION_PREFIX}:${locale}`;
}

export function peekLandingGiftsPricing(locale: Locale): LandingGiftsPricingPayload | undefined {
  if (typeof sessionStorage === "undefined") return undefined;
  try {
    const raw = sessionStorage.getItem(sessionKey(locale));
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as LandingGiftsPricingPayload;
    if (!parsed?.items?.length) return undefined;
    return parsed;
  } catch {
    return undefined;
  }
}

/** One random sample per browser tab session — does not reshuffle on tab switch. */
export async function fetchLandingGiftsPricing(locale: Locale): Promise<LandingGiftsPricingPayload> {
  const cached = peekLandingGiftsPricing(locale);
  if (cached) return cached;

  const data = await apiFetch<LandingGiftsPricingPayload>(
    `/public/gifts-pricing?locale=${encodeURIComponent(locale)}`,
    { skipAuthRefresh: true },
  );

  if (typeof sessionStorage !== "undefined" && data.items?.length) {
    try {
      sessionStorage.setItem(sessionKey(locale), JSON.stringify(data));
    } catch {
      /* quota */
    }
  }

  return data;
}