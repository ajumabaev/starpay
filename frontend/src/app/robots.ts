import type { MetadataRoute } from "next";

import { LOCALES } from "@/lib/i18n/locale";
import { SITE_URL } from "@/lib/seo";

/**
 * Locale-prefixed app routes (auth-gated shop). `/*\/shop` is deliberately NOT listed:
 * the landing links to it, so crawlers must be able to fetch it and see its `noindex`.
 */
const PRIVATE_APP_SEGMENTS = [
  "balance",
  "gifts",
  "inventory",
  "nfts",
  "orders",
  "premium",
  "profile",
  "rating",
  "referral",
  "rewards",
  "stars",
  "subscriptions",
  "tasks",
];

/** Search + AI crawlers that are explicitly welcome on the public landing. */
const ALLOWED_BOTS = [
  "Googlebot",
  "Bingbot",
  "YandexBot",
  "Applebot",
  "OAI-SearchBot",
  "GPTBot",
  "ChatGPT-User",
  "PerplexityBot",
  "Perplexity-User",
  "ClaudeBot",
  "Claude-SearchBot",
  "Claude-User",
  "Google-Extended",
  "Applebot-Extended",
];

// /media stays crawlable: gift artwork shown on the landing is served from there.
const disallow = [
  "/api/",
  ...PRIVATE_APP_SEGMENTS.flatMap((segment) => LOCALES.map((locale) => `/${locale}/${segment}`)),
];

export default function robots(): MetadataRoute.Robots {
  const host = new URL(SITE_URL).host;
  return {
    rules: [
      { userAgent: ALLOWED_BOTS, allow: ["/", "/llms.txt", "/llms-full.txt"], disallow },
      { userAgent: "*", allow: "/", disallow },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host,
  };
}
