import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { TelegramMiniAppRedirect } from "@/components/auth/telegram-mini-app-redirect";
import { isLocale, LOCALES } from "@/lib/i18n/locale";
import { OG_LOCALES } from "@/lib/seo";
import { getLandingSeoCopy, getSocialImage } from "@/lib/seo-copy";

export function generateStaticParams() {
  return LOCALES.map((lang) => ({ lang }));
}

/**
 * Locale-level defaults only. Canonical / hreflang are per page (landing and legal docs
 * set their own) — a shared canonical here pointed every page at the landing.
 */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ lang: string }>;
}): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const copy = getLandingSeoCopy(lang);
  return {
    description: copy.description,
    openGraph: {
      locale: OG_LOCALES[lang],
      description: copy.description,
      images: [getSocialImage(lang)],
    },
    twitter: {
      description: copy.description,
      images: [getSocialImage(lang).url],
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
