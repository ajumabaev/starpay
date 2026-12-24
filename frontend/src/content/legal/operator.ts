/** Public legal chrome. Update operator facts when business details are finalized. */
export const STARPAY_LEGAL = {
  name: "StarPay",
  legalUpdated: "03.12.2025",
  supportTelegram: "@star_pay_service_bot",
  supportEmail: "support@jumabaev.com",
  instagramUrl: "https://www.instagram.com/star_pay_service_bot/",
  siteName: "StarPay",
} as const;

export function starpayContactLines(locale: "ru" | "en" | "uz"): string[] {
  const tg = STARPAY_LEGAL.supportTelegram;
  if (locale === "en") {
    return [
      `${STARPAY_LEGAL.name} is an independent store that helps you buy digital products for Telegram, Stars, Premium and gifts, and is not Telegram or an official Telegram partner.`,
      `Questions? Message us on Telegram ${tg} or tap Support in the app.`,
    ];
  }
  if (locale === "uz") {
    return [
      `${STARPAY_LEGAL.name} mustaqil do‘kon: Telegram uchun yulduzlar, Premium va sovg‘alar sotib olishga yordam beradi va Telegram yoki uning rasmiy hamkori emas.`,
      `Savollar bo‘lsa, Telegram ${tg} yoki ilovadagi Qo‘llab-quvvatlash tugmasi.`,
    ];
  }
  return [
    `${STARPAY_LEGAL.name}, независимый магазин, помогает покупать цифровые товары для Телеграм: звезды, Premium и подарки, и не является Телеграм или официальным партнёром Телеграм.`,
    `По любым вопросам пишите в Телеграм ${tg} или в поддержку в приложении.`,
  ];
}