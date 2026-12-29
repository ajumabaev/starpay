import { notFound } from "next/navigation";

import { LandingFontScope } from "@/components/landing/landing-font-scope";
import { OfferTaplinkPage } from "@/components/offer/offer-taplink-page";
import { isLocale } from "@/lib/i18n/locale";
import { getOfferServerData } from "@/lib/landing-server-data";

export const dynamic = "force-dynamic";

export default async function InstallAppPage({
  params,
}: {
  params: Promise<{ lang: string }>;
}) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();

  const serverData = await getOfferServerData();

  return (
    <LandingFontScope>
      <noscript>
        <style>{`.offer-enter-fade,.offer-enter-scale{opacity:1!important;transform:none!important;animation:none!important}`}</style>
      </noscript>
      <OfferTaplinkPage serverData={serverData} install />
    </LandingFontScope>
  );
}
