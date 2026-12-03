/** Deep link to open the StarPay bot (Mini App entry). */
export function telegramBotUrl(botUsername?: string | null): string | null {
  const bot = (botUsername || "").trim().replace(/^@/, "");
  if (!bot) return null;
  return `https://t.me/${bot}`;
}