import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { TelegramMiniAppRedirect } from "@/components/auth/telegram-mini-app-redirect";
import { isLocale, LOCALES, type Locale } from "@/lib/i18n/locale";
import { languageAlternates } from "@/lib/seo";

export function generateStaticParams() {
  return LOCALES.map((lang) => ({ lang }));
}

const OG_LOCALES: Record<Locale, string> = {
  en: "en_US",
  ru: "ru_RU",
  uz: "uz_UZ",
};

export async function generateMetadata({
  params,
}: {
  params: Promise<{ lang: string }>;
}): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  return {
    alternates: {
      canonical: `/${lang}`,
      languages: languageAlternates("/"),
    },
    openGraph: {
      locale: OG_LOCALES[lang],
    },
  };
}

export default async function LangLayout({
  children,
  params,
}: Readonly<{
  children: React.ReactNode;
  params: Promise<{ lang: string }>;
}>) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();

  return <TelegramMiniAppRedirect>{children}</TelegramMiniAppRedirect>;
}
