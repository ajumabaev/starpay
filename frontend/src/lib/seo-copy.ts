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
    title: "Buy Telegram Stars & Premium in Uzbekistan (UZS), StarPay",
    description:
      "Buy Telegram Stars, Premium and gifts in Uzbekistani so'm. Pay by card; delivery to Telegram usually takes a few minutes.",
    keywords: [
      "buy Telegram Stars Uzbekistan",
      "Telegram Premium Uzbekistan",
      "Telegram Stars UZS",
      "Telegram gifts",
      "StarPay",
    ],
    ogAlt: "StarPay: Telegram Stars, Premium and gifts in UZS",
    definition:
      "StarPay is an independent store for buying Telegram Stars, Premium and gifts in Uzbekistani so'm. StarPay is not Telegram and not an official Telegram partner. Pay by card. Your purchase arrives in Telegram.",
    heroPhoneAlts: [
      "StarPay store home screen in Telegram with Stars, Premium and gifts",
      "StarPay Telegram Stars purchase screen with prices in UZS",
      "StarPay gifts catalog screen in the Telegram Mini App",
    ],
  },
  ru: {
    title: "Купить Телеграм звезды и Premium в Узбекистане за сумы, StarPay",
    description:
      "Покупка Телеграм звезд, Premium и подарков за узбекские сумы. Оплата картой, доставка в Телеграм обычно за несколько минут.",
    keywords: [
      "купить Телеграм звезды Узбекистан",
      "Телеграм Premium Узбекистан",
      "звезды Телеграм за сумы",
      "подарки Телеграм",
      "StarPay",
    ],
    ogAlt: "StarPay: Телеграм звезды, Premium и подарки за сумы",
    definition:
      "StarPay, независимый магазин для покупки звезд, Premium и подарков за узбекские сумы. StarPay не Телеграм и не официальный партнёр Телеграм. Оплата картой, покупка приходит в Телеграм. Бонусы за задания и реферальная программа дают звезды на баланс.",
    heroPhoneAlts: [
      "Главный экран магазина StarPay в Телеграм со звездами, Premium и подарками",
      "Экран покупки Телеграм звезд в StarPay с ценами в сумах",
      "Каталог подарков StarPay в мини-приложении Телеграм",
    ],
  },
  uz: {
    title: "Telegram yulduzlari va Premium so‘mda sotib olish, StarPay",
    description:
      "Telegram yulduzlari, Premium va sovg‘alarni so‘mda xarid qiling. Kartadan to‘lov, Telegramga odatda bir necha daqiqada yetkaziladi.",
    keywords: [
      "Telegram yulduzlari sotib olish",
      "Telegram Premium O‘zbekiston",
      "Telegram yulduzlari so‘mda",
      "Telegram sovg‘alari",
      "StarPay",
    ],
    ogAlt: "StarPay: Telegram yulduzlari, Premium va sovg‘alar so‘mda",
    definition:
      "StarPay, yulduzlar, Premium va sovg‘alarni so‘mda xarid qilish uchun mustaqil do‘kon. StarPay Telegram emas va Telegramning rasmiy hamkori emas. Kartadan to‘lang, xarid Telegramga yetkaziladi.",
    heroPhoneAlts: [
      "StarPay do‘konining Telegramdagi bosh ekrani: yulduzlar, Premium va sovg‘alar",
      "StarPay’da Telegram yulduzlari xarid qilish ekrani, narxlar so‘mda",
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
