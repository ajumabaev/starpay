import { STARPAY_LEGAL } from "@/content/legal/operator";
import { APP_LANGUAGES, type Locale } from "@/lib/i18n/locale";
import { getLegalDocument } from "@/lib/legal";
import { dictionaries, premiumPeriodLabel } from "@/lib/i18n";
import type { LandingServerData } from "@/lib/landing-server-data";
import { landingPremiumTierMonths, landingStarsTierQuantities } from "@/lib/landing-stars-pricing";
import { LEGAL_PATHS, localizedUrl, SITE_NAME, SITE_URL } from "@/lib/seo";
import { getLandingDefinition, getLandingSeoCopy } from "@/lib/seo-copy";

const LEGAL_DOCS = ["terms", "privacy", "cookies", "refunds"] as const;

function overview(): string[] {
  return [
    `# ${SITE_NAME}`,
    "",
    `> ${getLandingDefinition("en")}`,
    "",
    `${SITE_NAME} is an independent store. It is not Telegram and not an official Telegram partner. ${SITE_NAME} serves customers in Uzbekistan. Prices are in Uzbekistani so'm (UZS). The site and the Telegram Mini App are available in Uzbek, Russian and English. Payment is by card in UZS. Purchases are delivered to the Telegram account the customer specifies, usually within a few minutes.`,
    "",
    "## What you can buy",
    "- Telegram Stars: top up any @username or send Stars as a gift",
    "- Telegram Premium: 3/6/12 months, for yourself or as a gift",
    "- Telegram gifts: delivered to Telegram",
    "- Volume discounts on Stars and Premium (bigger order, cheaper per unit)",
    "",
    "## Bonuses and referral",
    "- Tasks: complete tasks in the app and earn Stars on your balance",
    "- Referral program: invite friends with your link, earn a share of their purchases in Stars",
    "- Bonus Stars can be spent in the shop or used to top up Telegram",
    "",
    "## Main pages",
    ...APP_LANGUAGES.map(({ id, label }) => `- [${SITE_NAME}, ${label}](${localizedUrl(id, "/")}): ${getLandingSeoCopy(id).description}`),
    ...APP_LANGUAGES.map(({ id, label }) => `- [${SITE_NAME} offer, ${label}](${localizedUrl(id, "/offer")}): taplink to buy Stars, Premium and gifts in Telegram.`),
    "",
    "## Legal",
    ...LEGAL_DOCS.flatMap((doc, index) =>
      APP_LANGUAGES.map(
        ({ id, label }) =>
          `- [${getLegalDocument(id, doc).title} (${label})](${localizedUrl(id, LEGAL_PATHS[index])})`,
      ),
    ),
    "",
    "## Contact",
    `- Telegram support: ${STARPAY_LEGAL.supportTelegram}`,
    `- Email: ${STARPAY_LEGAL.supportEmail}`,
    `- Instagram: ${STARPAY_LEGAL.instagramUrl}`,
    "",
    "## Optional",
    `- [Sitemap](${SITE_URL}/sitemap.xml)`,
    `- [Full details for language models](${SITE_URL}/llms-full.txt)`,
    "",
  ];
}

function priceLines(locale: Locale, data: LandingServerData): string[] {
  const t = dictionaries[locale];
  const lines: string[] = [];

  const stars = data.stars?.items ?? [];
  const starQuantities = new Set(landingStarsTierQuantities(stars));
  const starRows = stars.filter((row) => starQuantities.has(row.quantity));
  if (starRows.length) {
    lines.push("Telegram Stars:");
    for (const row of starRows) {
      lines.push(`- ${row.quantity} Stars: ${Math.round(Number(row.amount_fiat))} UZS`);
    }
  }

  const premium = data.premium?.items ?? [];
  const months = new Set(landingPremiumTierMonths(premium));
  const premiumRows = premium.filter((row) => months.has(row.quantity));
  if (premiumRows.length) {
    lines.push("", "Telegram Premium:");
    for (const row of premiumRows) {
      lines.push(`- ${premiumPeriodLabel(t, row.quantity)}: ${Math.round(Number(row.amount_fiat))} UZS`);
    }
  }

  return lines;
}

/** /llms.txt — concise map of the site for language models. */
export function buildLlmsTxt(): string {
  return overview().join("\n");
}

/** /llms-full.txt — the same facts plus current prices. */
function giftSampleLines(data: LandingServerData): string[] {
  const gifts = data.gifts?.items ?? [];
  if (!gifts.length) return [];
  const lines: string[] = ["Telegram gifts (sample, UZS):"];
  for (const gift of gifts.slice(0, 5)) {
    const price = Math.round(Number(gift.amount_fiat));
    if (!Number.isFinite(price) || price <= 0) continue;
    lines.push(`- ${gift.title ?? gift.gift_id}: ${price} UZS`);
  }
  return lines.length > 1 ? lines : [];
}

export function buildLlmsFullTxt(data: LandingServerData): string {
  const sections: string[] = [...overview()];

  const prices = [...priceLines("en", data), ...giftSampleLines(data)];
  if (prices.length) {
    sections.push(`## Current prices (UZS, updated ${data.updatedAt})`, "", ...prices, "");
  }

  return sections.join("\n");
}
