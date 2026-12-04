import type { Locale } from "@/lib/i18n/locale";
import { absoluteUrl } from "@/lib/seo";

type LandingSeoCopy = {
  title: string;
  description: string;
  keywords: string[];
  ogAlt: string;
  /** Answer-first definition: JSON-LD description and llms.txt (not shown in the hero). */
  definition: string;
  heroPhoneAlts: [string, string, string];
};

const COPY: Record<Locale, LandingSeoCopy> = {
  en: {
    title: "Buy Telegram Stars & Premium in Uzbekistan (UZS) — StarPay",
    description:
      "Buy Telegram Stars, Premium and gifts in Uzbekistani so'm. Pay with Click or Payme; delivery to Telegram usually takes a few minutes.",
    keywords: [
      "buy Telegram Stars Uzbekistan",
      "Telegram Premium Uzbekistan",
      "Telegram Stars UZS",
      "Telegram gifts",
      "Telegram NFT",
      "StarPay",
    ],
    ogAlt: "StarPay — Telegram Stars, Premium and gifts in UZS",
    definition:
      "StarPay is a Telegram store for buying Stars, Premium, gifts, and NFTs in Uzbekistani so'm. Pay with Click or Payme — your purchase arrives in Telegram.",
    heroPhoneAlts: [
      "StarPay store home screen in Telegram with Stars, Premium and gifts",
      "StarPay Telegram Stars purchase screen with prices in UZS",
      "StarPay gifts catalog screen in the Telegram Mini App",
    ],
  },
  ru: {
    title: "Купить Telegram Stars и Premium в Узбекистане за сумы — StarPay",
    description:
      "Покупка Telegram Stars, Premium и подарков за узбекские сумы. Оплата через Click и Payme, доставка в Telegram обычно за несколько минут.",
    keywords: [
      "купить Telegram Stars Узбекистан",
      "Telegram Premium Узбекистан",
      "звезды Telegram за сумы",
      "подарки Telegram",
      "NFT Telegram",
      "StarPay",
    ],
    ogAlt: "StarPay — Telegram Stars, Premium и подарки за сумы",
    definition:
      "StarPay — магазин в Telegram для покупки Stars, Premium, подарков и NFT за узбекские сумы. Оплата через Click или Payme, покупка приходит в Telegram. Бонусы за задания и реферальная программа — Stars на баланс.",
    heroPhoneAlts: [
      "Главный экран магазина StarPay в Telegram со Stars, Premium и подарками",
      "Экран покупки Telegram Stars в StarPay с ценами в сумах",
      "Каталог подарков StarPay в мини-приложении Telegram",
    ],
  },
  uz: {
    title: "Telegram Stars va Premium so‘mda sotib olish — StarPay",
    description:
      "Telegram Stars, Premium va sovg‘alarni so‘mda xarid qiling. Click va Payme orqali to‘lov, Telegramga odatda bir necha daqiqada yetkaziladi.",
    keywords: [
      "Telegram Stars sotib olish",
      "Telegram Premium O‘zbekiston",
      "Telegram Stars so‘mda",
      "Telegram sovg‘alari",
      "Telegram NFT",
      "StarPay",
    ],
    ogAlt: "StarPay — Telegram Stars, Premium va sovg‘alar so‘mda",
    definition:
      "StarPay — Stars, Premium, sovg‘alar va NFTlarni so‘mda xarid qilish uchun Telegram do‘koni. Click yoki Payme orqali to‘lang — xarid Telegramga yetkaziladi.",
    heroPhoneAlts: [
      "StarPay do‘konining Telegramdagi bosh ekrani: Stars, Premium va sovg‘alar",
      "StarPay’da Telegram Stars xarid qilish ekrani, narxlar so‘mda",
      "StarPay sovg‘alar katalogi Telegram mini ilovasida",
    ],
  },
};

export function getLandingSeoCopy(locale: Locale): LandingSeoCopy {
  return COPY[locale];
}

/** Localized 1200×630 share card (static PNG in /public/og). */
export function getSocialImage(locale: Locale) {
  return {
    url: absoluteUrl(`/og/${locale}.png`),
    width: 1200,
    height: 630,
    alt: COPY[locale].ogAlt,
  };
}

/** Answer-first definition used in JSON-LD and llms.txt. */
export function getLandingDefinition(locale: Locale): string {
  return COPY[locale].definition;
}
