import type { MetadataRoute } from "next";

import { LOCALES } from "@/lib/i18n/locale";
import { INDEXABLE_PATHS, SITE_URL, languageAlternates } from "@/lib/seo";

export default function sitemap(): MetadataRoute.Sitemap {
  const now = new Date();

  return INDEXABLE_PATHS.flatMap((path) => {
    const suffix = path === "/" ? "" : path;
    const alternates = { languages: languageAlternates(path) };
    return LOCALES.map((locale) => ({
      url: `${SITE_URL}/${locale}${suffix}`,
      lastModified: now,
      changeFrequency: "daily" as const,
      priority: path === "/" ? 1 : 0.9,
      alternates,
    }));
  });
}
