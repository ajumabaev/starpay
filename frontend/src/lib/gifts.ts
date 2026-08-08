export type TelegramGift = {
  id: string;
  gift_id: string;
  star_count: number;
  is_animated: boolean;
  title: string;
  title_en?: string;
  title_ru?: string;
  title_uz?: string;
  media_revision_id?: string;
  preview_url?: string;
  thumb_url?: string;
  animated_url?: string;
  /** Fiat price from list/detail (one Fragment sample per page, not per card). */
  amount_fiat?: string;
  fiat_currency?: string;
  amount_fiat_before_discount?: string;
  subscription_discount_percent?: string;
};

export type GiftOrderSnapshot = {
  telegram_gift_id?: string;
  star_count?: number;
  title_en?: string;
  title_ru?: string;
  title_uz?: string;
  anonymous?: boolean;
  message?: string;
  media_revision_id?: string;
  preview_url?: string;
  animated_url?: string;
  thumb_url?: string;
};

export function giftDisplayTitle(
  gift: Pick<TelegramGift, "title" | "title_en" | "title_ru" | "title_uz" | "gift_id"> | GiftOrderSnapshot | null | undefined,
  locale: string,
): string {
  if (!gift) return "";
  const loc = (locale || "en").toLowerCase().slice(0, 2);
  if ("title" in gift && gift.title?.trim()) return gift.title.trim();
  const map: Record<string, string | undefined> = {
    en: gift.title_en,
    ru: gift.title_ru,
    uz: gift.title_uz,
  };
  for (const key of [loc, "en", "ru", "uz"]) {
    const val = (map[key] || "").trim();
    if (val) return val;
  }
  return ("gift_id" in gift ? gift.gift_id : gift.telegram_gift_id) || "";
}
