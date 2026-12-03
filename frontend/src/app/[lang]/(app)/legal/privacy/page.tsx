"use client";

import { LandingLegalPage } from "@/components/landing/landing-legal-page";
import { useLocaleContext } from "@/components/locale-provider";

export default function LegalPrivacyPage() {
  const { locale } = useLocaleContext();
  return <LandingLegalPage locale={locale} doc="privacy" />;
}