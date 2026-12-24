import type { Locale } from "@/lib/i18n/locale";

export const LEGAL_SLUGS = ["terms", "privacy", "cookies", "refunds"] as const

export type LegalSlug = (typeof LEGAL_SLUGS)[number];

export type LandingLegalDocId = LegalSlug;

export interface LegalSection {
  heading: string;
  paragraphs: string[];
}

export interface LegalDocument {
  slug: LegalSlug;
  title: string;
  intro: string;
  updated: string;
  sections: LegalSection[];
}

export interface LegalUi {
  updatedLabel: string;
}

export interface LegalBundle {
  ui: LegalUi;
  docs: Record<LegalSlug, LegalDocument>;
}

export type { Locale };