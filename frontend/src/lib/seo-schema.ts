import { STARPAY_LEGAL } from "@/content/legal/operator";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";
import type { Locale } from "@/lib/i18n/locale";
import { resolveLandingFooterContacts } from "@/lib/landing-footer-contacts";
import type { LandingServerData } from "@/lib/landing-server-data";
import {
  landingPremiumTierMonths,
  landingStarsTierQuantities,
  type LandingStarsPriceRow,
} from "@/lib/landing-stars-pricing";
import { absoluteUrl, localizedUrl, SITE_NAME, SITE_URL } from "@/lib/seo";
import { getLandingDefinition, getLandingSeoCopy } from "@/lib/seo-copy";

type JsonLdNode = Record<string, unknown>;

const ORG_ID = `${SITE_URL}/#organization`;
const WEBSITE_ID = `${SITE_URL}/#website`;

const COUNTRY_UZ = { "@type": "Country", name: "Uzbekistan" } as const;

const SUPPORT_TELEGRAM_URL = `https://t.me/${STARPAY_LEGAL.supportTelegram.replace(/^@/, "")}`;

function organizationNode(data: LandingServerData): JsonLdNode {
  const contacts = resolveLandingFooterContacts({
    botUsername: data.config?.bot_username,
    communityUrl: data.config?.community_url,
    supportUrl: data.config?.support_url,
  });
  const telegram = contacts.telegram ?? SUPPORT_TELEGRAM_URL;
  const sameAs = [telegram, contacts.instagram].filter((url): url is string => Boolean(url));
  const email = contacts.email?.replace(/^mailto:/i, "") ?? null;
  const contactPoint: JsonLdNode[] = [
    {
      "@type": "ContactPoint",
      contactType: "customer support",
      areaServed: "UZ",
      availableLanguage: ["uz", "ru", "en"],
      url: SUPPORT_TELEGRAM_URL,
      ...(email ? { email } : {}),
    },
  ];

  return {
    "@type": "Organization",
    "@id": ORG_ID,
    name: SITE_NAME,
    url: SITE_URL,
    logo: absoluteUrl("/web-app-manifest-512x512.png"),
    areaServed: COUNTRY_UZ,
    knowsAbout: [
      "Telegram Stars",
      "Telegram Premium",
      "Telegram gifts",
      "Telegram NFT gifts",
      "Telegram referral program",
      "Telegram tasks and bonuses",
      "Buy Stars Uzbekistan",
      "Buy Telegram Premium Uzbekistan",
    ],
    ...(sameAs.length ? { sameAs } : {}),
    ...(contactPoint.length ? { contactPoint } : {}),
  };
}

function offerNode(name: string, row: LandingStarsPriceRow, url: string): JsonLdNode | null {
  const price = Math.round(Number(row.amount_fiat));
  if (!Number.isFinite(price) || price <= 0) return null;
  return {
    "@type": "Offer",
    name,
    price,
    priceCurrency: "UZS",
    availability: "https://schema.org/InStock",
    url,
    areaServed: COUNTRY_UZ,
  };
}

function offerNodes(locale: Locale, data: LandingServerData, url: string): JsonLdNode[] {
  const t = dictionaries[locale];
  const offers: JsonLdNode[] = [];

  const starRows = data.stars?.items ?? [];
  const starQuantities = new Set(landingStarsTierQuantities(starRows));
  for (const row of starRows) {
    if (!starQuantities.has(row.quantity)) continue;
    const name = t.landingPriceStarsAmount.replace("{count}", String(row.quantity));
    const node = offerNode(name, row, url);
    if (node) offers.push(node);
  }

  const premiumRows = data.premium?.items ?? [];
  const premiumMonths = new Set(landingPremiumTierMonths(premiumRows));
  for (const row of premiumRows) {
    if (!premiumMonths.has(row.quantity)) continue;
    const node = offerNode(`Telegram Premium — ${premiumPeriodLabel(t, row.quantity)}`, row, url);
    if (node) offers.push(node);
  }

  for (const gift of data.gifts?.items ?? []) {
    const price = Math.round(Number(gift.amount_fiat));
    if (!Number.isFinite(price) || price <= 0) continue;
    offers.push({
      "@type": "Offer",
      name: `Telegram gift — ${gift.title ?? gift.gift_id}`,
      price,
      priceCurrency: "UZS",
      availability: "https://schema.org/InStock",
      url,
      areaServed: COUNTRY_UZ,
    });
  }

  return offers;
}

/** One JSON-LD graph for the landing: Organization, WebSite, WebPage, and Service. */
export function buildLandingJsonLd(locale: Locale, data: LandingServerData): JsonLdNode {
  const copy = getLandingSeoCopy(locale);
  const url = localizedUrl(locale, "/");
  const pageId = `${url}#webpage`;
  const offers = offerNodes(locale, data, url);

  const graph: JsonLdNode[] = [
    organizationNode(data),
    {
      "@type": "WebSite",
      "@id": WEBSITE_ID,
      url: SITE_URL,
      name: SITE_NAME,
      inLanguage: ["uz", "ru", "en"],
      publisher: { "@id": ORG_ID },
    },
    {
      "@type": "WebPage",
      "@id": pageId,
      url,
      name: copy.title,
      description: copy.description,
      inLanguage: locale,
      isPartOf: { "@id": WEBSITE_ID },
      about: { "@id": ORG_ID },
      dateModified: data.updatedAt,
    },
    {
      "@type": "Service",
      "@id": `${url}#service`,
      name: `${SITE_NAME} — Telegram Stars, Premium, gifts, NFT`,
      serviceType: "Telegram Stars, Telegram Premium, gifts and NFT reseller",
      description: getLandingDefinition(locale),
      provider: { "@id": ORG_ID },
      areaServed: COUNTRY_UZ,
      inLanguage: locale,
      paymentAccepted: ["Click", "Payme", "Card (UZS)"],
      currenciesAccepted: "UZS",
      audience: { "@type": "Audience", geographicArea: COUNTRY_UZ },
      ...(offers.length
        ? { hasOfferCatalog: { "@type": "OfferCatalog", name: copy.title, itemListElement: offers } }
        : {}),
    },
  ];

  return { "@context": "https://schema.org", "@graph": graph };
}
