"use client";

import { LandingLegalDocumentHeader } from "@/components/landing/landing-legal-document-header";
import { LandingLegalSections } from "@/components/landing/landing-legal-sections";
import { landingContainerClass, LANDING_HEADER_HEIGHT_PX } from "@/components/landing/landing-layout";
import { cn } from "@/lib/cn";
import { getLegalBundle, getLegalDocument, type LandingLegalDocId } from "@/lib/legal";
import { dictionaries, type Locale } from "@/lib/i18n";

export type { LandingLegalDocId } from "@/lib/legal";

export function LandingLegalPage({
  locale,
  doc,
  className,
}: {
  locale: Locale;
  doc: LandingLegalDocId;
  className?: string;
}) {
  const t = dictionaries[locale];
  const bundle = getLegalBundle(locale);
  const document = getLegalDocument(locale, doc);

  return (
    <div
      className={cn(
        "landing-shell flex min-h-dvh flex-col max-sm:overflow-x-clip bg-background text-foreground",
        className,
      )}
    >
      <LandingLegalDocumentHeader
        locale={locale}
        homeAria={t.landingLegalHomeAria}
        closeLabel={t.close}
      />
      <main
        id="main"
        className="flex-1 overflow-x-clip"
        style={{ paddingTop: LANDING_HEADER_HEIGHT_PX }}
      >
        <div className={cn(landingContainerClass, "py-8 sm:py-14")}>
          <article className="mx-auto max-w-3xl">
            <h1 className="text-2xl font-semibold leading-tight tracking-tight text-foreground sm:text-3xl">
              {document.title}
            </h1>
            {document.intro ? (
              <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">{document.intro}</p>
            ) : null}
            <p className="mt-4 text-sm text-muted-foreground">
              {bundle.ui.updatedLabel} {document.updated}
            </p>

            {document.sections.length > 0 ? (
              <div className="mt-8 border-t border-border-subtle pt-8">
                <LandingLegalSections sections={document.sections} />
              </div>
            ) : null}
          </article>
        </div>
      </main>
    </div>
  );
}