import { legalEn } from "@/content/legal/en";
import { legalRu } from "@/content/legal/ru";
import { legalUz } from "@/content/legal/uz";
import type { Locale } from "@/lib/i18n/locale";
import {
  LEGAL_SLUGS,
  type LandingLegalDocId,
  type LegalBundle,
  type LegalDocument,
  type LegalSlug,
} from "@/types/legal";

const catalog: Record<Locale, LegalBundle> = {
  ru: legalRu,
  en: legalEn,
  uz: legalUz,
};

export function isLegalSlug(value: string): value is LegalSlug {
  return (LEGAL_SLUGS as readonly string[]).includes(value);
}

export function getLegalBundle(locale: Locale): LegalBundle {
  return catalog[locale] ?? catalog.ru;
}

export function getLegalDocument(locale: Locale, slug: LandingLegalDocId): LegalDocument {
  return getLegalBundle(locale).docs[slug];
}

export { LEGAL_SLUGS, type LandingLegalDocId };