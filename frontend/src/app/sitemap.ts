import type { MetadataRoute } from "next";

import { LOCALES } from "@/lib/i18n/locale";
import { languageAlternates, localizedUrl } from "@/lib/seo";

/** The landing is the only public page — everything else sits behind the auth gate. */
export default function sitemap(): MetadataRoute.Sitemap {
  const alternates = { languages: languageAlternates("/") };
  return LOCALES.map((locale) => ({
    url: localizedUrl(locale, "/"),
    // Prices on the landing are refreshed daily.
    lastModified: new Date(),
    changeFrequency: "daily" as const,
    priority: 1,
    alternates,
  }));
}