/** Public legal chrome. Update operator facts when business details are finalized. */
export const STARPAY_LEGAL = {
  name: "StarPay",
  legalUpdated: "03.12.2025",
  supportTelegram: "@star_pay_service_bot",
  siteName: "StarPay",
} as const;

export function starpayContactLines(locale: "ru" | "en" | "uz"): string[] {
  const tg = STARPAY_LEGAL.supportTelegram;
  if (locale === "en") {
    return [
      `${STARPAY_LEGAL.name} helps you buy digital products for Telegram: Stars, Premium, gifts, and NFTs.`,
      `Questions? Message us on Telegram ${tg} or tap Support in the app.`,
    ];
  }
  if (locale === "uz") {
    return [
      `${STARPAY_LEGAL.name} Telegram uchun Stars, Premium, sovg‘alar va NFT sotib olishga yordam beradi.`,
      `Savollar bo‘lsa, Telegram ${tg} yoki ilovadagi Qo‘llab-quvvatlash tugmasi.`,
    ];
  }
  return [
    `${STARPAY_LEGAL.name} помогает покупать цифровые товары для Telegram: Stars, Premium, подарки и NFT.`,
    `По любым вопросам пишите в Telegram ${tg} или в поддержку в приложении.`,
  ];
}