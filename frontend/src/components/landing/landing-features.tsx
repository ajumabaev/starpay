"use client";

import { Gift } from "@phosphor-icons/react";
import { CrownIcon } from "@/components/icons/crown-icon";
import { StarIcon } from "@/components/icons/star-icon";
import { landingContainerClass } from "@/components/landing/landing-layout";
import { LandingRevealGroup, LandingRevealItem } from "@/components/landing/landing-reveal";
import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";

type FeatureId = "stars" | "premium" | "gifts";

const FEATURES: {
  id: FeatureId;
  titleKey: "productStars" | "productPremium" | "productGifts";
  descKey:
    | "landingFeatureCardDesc_stars"
    | "landingFeatureCardDesc_premium"
    | "landingFeatureCardDesc_gifts";
  anchorId: string;
}[] = [
  {
    id: "stars",
    titleKey: "productStars",
    descKey: "landingFeatureCardDesc_stars",
    anchorId: "landing-feature-stars",
  },
  {
    id: "premium",
    titleKey: "productPremium",
    descKey: "landingFeatureCardDesc_premium",
    anchorId: "landing-feature-premium",
  },
  {
    id: "gifts",
    titleKey: "productGifts",
    descKey: "landingFeatureCardDesc_gifts",
    anchorId: "landing-feature-gifts",
  },
];

function FeatureIcon({ id }: { id: FeatureId }) {
  const glyphClass = cn(
    "shrink-0",
    id === "stars" && "h-7 w-7 scale-110",
    id === "premium" && "h-7 w-7",
    id === "gifts" && "h-7 w-7",
  );

  if (id === "stars") {
    return <StarIcon className={glyphClass} color="currentColor" />;
  }
  if (id === "premium") {
    return <CrownIcon className={glyphClass} color="currentColor" />;
  }
  return <Gift className={glyphClass} weight="fill" aria-hidden />;
}

export function LandingFeatures({
  locale,
  className,
}: {
  locale: Locale;
  className?: string;
}) {
  const t = dictionaries[locale];

  return (
    <section
      id="landing-features"
      className={cn("landing-features py-14 sm:py-16 lg:py-20", className)}
    >
      <div className={landingContainerClass}>
        <h2 className="[text-wrap:balance] mb-8 px-2 text-center text-2xl font-bold tracking-tight text-foreground sm:mb-10 sm:px-0 sm:text-3xl lg:text-4xl">
          {t.landingFeaturesTitleBefore}
          <span className="text-primary">{t.landingFeaturesTitleHighlight}</span>
          {t.landingFeaturesTitleAfter}
        </h2>
        <LandingRevealGroup
          as="ul"
          className="grid list-none gap-3 p-0 sm:grid-cols-2 sm:gap-4 lg:grid-cols-3 lg:gap-3"
        >
          {FEATURES.map(({ id, titleKey, descKey, anchorId }) => (
            <LandingRevealItem
              key={id}
              as="li"
              id={anchorId}
            >
              <article
                className={cn(
                  "flex h-full min-h-[13rem] flex-col items-center justify-center rounded-2xl bg-surface p-4 text-center sm:min-h-[15.5rem] sm:p-5",
                )}
              >
                <div className="flex w-full max-w-[16rem] flex-col items-center text-center">
                  <div
                    className="mb-5 flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
                    aria-hidden
                  >
                    <FeatureIcon id={id} />
                  </div>
                  <h3 className="flex min-h-[1.5rem] w-full items-center justify-center text-base font-semibold tracking-tight text-foreground">
                    {t[titleKey]}
                  </h3>
                  <p className="mt-2 flex min-h-[calc(0.875rem*1.625*2)] w-full justify-center text-sm leading-relaxed text-muted-foreground">
                    {t[descKey]}
                  </p>
                </div>
              </article>
            </LandingRevealItem>
          ))}
        </LandingRevealGroup>
      </div>
    </section>
  );
}