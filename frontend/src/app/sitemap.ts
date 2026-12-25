import { LOCALES } from "@/lib/i18n/locale";
import type { MetadataRoute } from "next";

import { INDEXABLE_PATHS, languageAlternates, localizedUrl } from "@/lib/seo";

/** Landing + public legal docs; everything else sits behind the auth gate. */
export default function sitemap(): MetadataRoute.Sitemap {
  return INDEXABLE_PATHS.flatMap((path) => {
    const alternates = { languages: languageAlternates(path) };
    const isLanding = path === "/";
    const isOffer = path === "/offer";
    return LOCALES.map((locale) => ({
      url: localizedUrl(locale, path),
      lastModified: new Date(),
      changeFrequency: isLanding || isOffer ? ("daily" as const) : ("monthly" as const),
      priority: isLanding ? 1 : isOffer ? 0.8 : 0.3,
      alternates,
    }));
  });
}