import { telegramBotUrl } from "@/lib/telegram-bot-link";

export type OfferBotStart = "premium" | "stars" | "gifts";

/** Bot deep link with a product start payload, same role as the starpay.uz taplink cards. */
export function offerBotStartUrl(
  botUsername: string | null | undefined,
  start: OfferBotStart,
): string | null {
  const base = telegramBotUrl(botUsername);
  if (!base) return null;
  return `${base}?start=${encodeURIComponent(start)}`;
}
