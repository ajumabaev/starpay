import type { Locale } from "@/lib/i18n/locale";
import type { OfferServerData } from "@/lib/landing-server-data";
import { localizedUrl, SITE_NAME, SITE_URL } from "@/lib/seo";
import { getLandingDefinition, getOfferSeoCopy } from "@/lib/seo-copy";

/** JSON-LD for the public taplink at /offer. */
export function buildOfferJsonLd(locale: Locale, data: OfferServerData): Record<string, unknown> {
  const copy = getOfferSeoCopy(locale);
  const url = localizedUrl(locale, "/offer");

  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "WebPage",
        "@id": `${url}#webpage`,
        url,
        name: copy.title,
        description: copy.description,
        inLanguage: locale,
        isPartOf: { "@type": "WebSite", name: SITE_NAME, url: SITE_URL },
        dateModified: data.updatedAt,
      },
      {
        "@type": "Service",
        "@id": `${url}#service`,
        name: `${SITE_NAME}: Telegram Stars, Premium, gifts`,
        description: getLandingDefinition(locale),
        provider: { "@type": "Organization", name: SITE_NAME, url: SITE_URL },
        areaServed: { "@type": "Country", name: "Uzbekistan" },
        inLanguage: locale,
      },
    ],
  };
}
