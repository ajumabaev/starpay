import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExternalLandingPage } from "@/components/landing/external-landing-page";
import { LandingFontScope } from "@/components/landing/landing-font-scope";
import { JsonLd } from "@/components/seo/json-ld";
import { isLocale } from "@/lib/i18n/locale";
import { getLandingServerData } from "@/lib/landing-server-data";
import { OG_LOCALES, pageAlternates, SITE_NAME, localizedUrl } from "@/lib/seo";
import { getLandingSeoCopy, getSocialImage } from "@/lib/seo-copy";
import { buildLandingJsonLd } from "@/lib/seo-schema";

/** Prices come from the public API (cached 10 min per fetch) — the HTML must carry them. */
export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ lang: string }>;
}): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const copy = getLandingSeoCopy(lang);
  const url = localizedUrl(lang, "/");

  return {
    title: { absolute: copy.title },
    description: copy.description,
    keywords: copy.keywords,
    alternates: pageAlternates(lang, "/"),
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

export default async function LandingPage({
  params,
}: {
  params: Promise<{ lang: string }>;
}) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();

  const serverData = await getLandingServerData(lang);

  return (
    <LandingFontScope>
      <JsonLd data={buildLandingJsonLd(lang, serverData)} />
      {/* Reveal animations start hidden until hydration — keep content readable without JS. */}
      <noscript>
        <style>{`.landing-reveal,.landing-reveal-item,.landing-reveal-group>*{opacity:1!important;transform:none!important}`}</style>
      </noscript>
      <ExternalLandingPage serverData={serverData} />
    </LandingFontScope>
  );
}
