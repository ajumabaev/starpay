import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { LandingFontScope } from "@/components/landing/landing-font-scope";
import { OfferTaplinkPage } from "@/components/offer/offer-taplink-page";
import { JsonLd } from "@/components/seo/json-ld";
import { isLocale } from "@/lib/i18n/locale";
import { getOfferServerData } from "@/lib/landing-server-data";
import { buildOfferJsonLd } from "@/lib/offer-json-ld";
import { OG_LOCALES, pageAlternates, SITE_NAME, localizedUrl } from "@/lib/seo";
import { getOfferSeoCopy, getSocialImage } from "@/lib/seo-copy";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ lang: string }>;
}): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const copy = getOfferSeoCopy(lang);
  const url = localizedUrl(lang, "/offer");

  return {
    title: { absolute: copy.title },
    description: copy.description,
    keywords: copy.keywords,
    alternates: pageAlternates(lang, "/offer"),
    robots: { index: true, follow: true },
    openGraph: {
      type: "website",
      siteName: SITE_NAME,
      url,
      title: copy.title,
      description: copy.description,
      locale: OG_LOCALES[lang],
      alternateLocale: Object.entries(OG_LOCALES)
        .filter(([code]) => code !== lang)
        .map(([, value]) => value),
      images: [getSocialImage(lang)],
    },
    twitter: {
      card: "summary_large_image",
      title: copy.title,
      description: copy.description,
      images: [getSocialImage(lang).url],
    },
  };
}

export default async function OfferPage({
  params,
}: {
  params: Promise<{ lang: string }>;
}) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();

  const serverData = await getOfferServerData();

  return (
    <LandingFontScope>
      <link rel="preload" href="/offer/premium.json" as="fetch" crossOrigin="anonymous" />
      <link rel="preload" href="/offer/stars.json" as="fetch" crossOrigin="anonymous" />
      <link rel="preload" href="/offer/gifts.json" as="fetch" crossOrigin="anonymous" />
      <noscript>
        <style>{`.offer-enter-fade,.offer-enter-scale{opacity:1!important;transform:none!important;animation:none!important}`}</style>
      </noscript>
      <JsonLd data={buildOfferJsonLd(lang, serverData)} />
      <OfferTaplinkPage serverData={serverData} />
    </LandingFontScope>
  );
}
