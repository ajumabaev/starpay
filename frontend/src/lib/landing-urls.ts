import { telegramBotUrl } from "@/lib/telegram-bot-link";

/** Mini App shop entry — `/shop` startapp when bot username is known. */
export function landingShopUrl(botUsername?: string | null): string {
  const fromBot = telegramBotUrl(botUsername);
  if (fromBot) return `${fromBot}/shop`;
  return "https://t.me/star_pay_service_bot/shop";
}