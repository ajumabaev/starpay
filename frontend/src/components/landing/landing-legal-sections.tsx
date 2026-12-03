import type { LegalSection } from "@/types/legal";

export function LandingLegalSections({ sections }: { sections: LegalSection[] }) {
  return (
    <div className="divide-y divide-border-subtle">
      {sections.map((section, index) => (
        <section key={section.heading} className="py-7 first:pt-0 last:pb-0">
          <div className="flex items-start gap-2.5 sm:gap-4">
            <p className="shrink-0 pt-0.5 text-sm font-medium tabular-nums text-muted-foreground">
              {String(index + 1).padStart(2, "0")}
            </p>
            <div className="min-w-0 flex-1">
              <h2 className="text-lg font-semibold leading-snug text-foreground">{section.heading}</h2>
              <div className="mt-3 space-y-3">
                {section.paragraphs.map((paragraph) => (
                  <p key={paragraph} className="text-sm leading-relaxed text-muted-foreground">
                    {paragraph}
                  </p>
                ))}
              </div>
            </div>
          </div>
        </section>
      ))}
    </div>
  );
}