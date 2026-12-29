import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { LandingFontScope } from "@/components/landing/landing-font-scope";
import { LandingLegalPage, type LandingLegalDocId } from "@/components/landing/landing-legal-page";
import { isLocale } from "@/lib/i18n/locale";
import { getLegalDocument } from "@/lib/legal";
import { OG_LOCALES, pageAlternates, SITE_NAME } from "@/lib/seo";
import { getSocialImage } from "@/lib/seo-copy";

type LegalParams = { params: Promise<{ lang: string }> };

/** Server metadata for a public legal document: title, canonical, hreflang, indexable. */
export function legalMetadata(doc: LandingLegalDocId) {
  return async function generateMetadata({ params }: LegalParams): Promise<Metadata> {
    const { lang } = await params;
    if (!isLocale(lang)) return {};
    const { title } = getLegalDocument(lang, doc);
    return {
      title,
      alternates: pageAlternates(lang, `/legal/${doc}`),
      robots: { index: true, follow: true },
      openGraph: {
        type: "article",
        siteName: SITE_NAME,
        title,
        locale: OG_LOCALES[lang],
        images: [getSocialImage(lang)],
      },
    };
  };
}

export function legalPage(doc: LandingLegalDocId) {
  return async function LegalRoute({ params }: LegalParams) {
    const { lang } = await params;
    if (!isLocale(lang)) notFound();
    return (
      <LandingFontScope>
        <LandingLegalPage locale={lang} doc={doc} />
      </LandingFontScope>
    );
  };
}