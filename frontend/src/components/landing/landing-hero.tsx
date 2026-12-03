"use client";

import type { CSSProperties } from "react";

import { LANDING_HEADER_HEIGHT_PX, landingContainerClass } from "@/components/landing/landing-layout";
import { LandingHeroPhones } from "@/components/landing/landing-hero-phones";
import { LandingHeroEnter, LandingHeroEnterItem } from "@/components/landing/landing-reveal";
import { LandingShopCta } from "@/components/landing/landing-shop-cta";
import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";

export function LandingHero({
  locale,
  shopUrl,
  className,
}: {
  locale: Locale;
  shopUrl: string;
  className?: string;
}) {
  const t = dictionaries[locale];
  const titleLines = t.landingTitle.split("\n");
  const titlePrimary = titleLines.length > 1 ? titleLines.slice(1).join("\n") : null;
  const titleLead = titleLines[0];

  return (
    <section
      id="landing-hero"
      className={cn("landing-hero relative flex flex-col overflow-visible pb-8 sm:pb-10", className)}
      style={{ "--landing-header-h": `${LANDING_HEADER_HEIGHT_PX}px` } as CSSProperties}
    >
      <div
        className={cn(
          "pointer-events-none absolute bottom-[18%] left-1/2 h-[min(560px,52vh)] w-[min(720px,105vw)] -translate-x-1/2 rounded-full bg-primary/12 blur-[110px]",
        )}
        aria-hidden
      />

      <div
        className={cn(
          landingContainerClass,
          "relative flex flex-col pb-0 pt-[calc(var(--landing-header-h)+2rem)] max-sm:pt-[calc(var(--landing-header-h)+6rem)] sm:pt-[calc(var(--landing-header-h)+2.5rem)] lg:pt-[calc(var(--landing-header-h)+3rem)]",
        )}
      >
        <LandingHeroEnter className="flex w-full shrink-0 flex-col items-center text-center">
          <LandingHeroEnterItem>
            <h1 className="[text-wrap:balance] text-[2.25rem] font-extrabold uppercase leading-[1.08] tracking-tight text-foreground sm:text-[64px] sm:leading-[1.05]">
              <span className="block">{titleLead}</span>
              {titlePrimary ? <span className="block text-primary">{titlePrimary}</span> : null}
            </h1>
          </LandingHeroEnterItem>
          <LandingHeroEnterItem>
            <p className="mt-5 max-w-xl text-sm leading-relaxed text-muted-foreground sm:text-[15px]">
              {t.landingSubtitle}
            </p>
          </LandingHeroEnterItem>
          <LandingHeroEnterItem>
            <LandingShopCta
              className="mt-9 shadow-[0_18px_50px_-12px_color-mix(in_srgb,var(--primary)_55%,transparent)]"
              onClick={() => {
                window.location.href = shopUrl;
              }}
            >
              {t.landingCta}
            </LandingShopCta>
          </LandingHeroEnterItem>
        </LandingHeroEnter>

        <div className="relative mt-8 w-full overflow-visible sm:mt-10 lg:mt-14">
          <LandingHeroPhones imageAlt={t.landingHeroPhoneAlt} />
        </div>
      </div>

      <div
        className="pointer-events-none absolute inset-x-0 bottom-0 z-20 h-56 bg-gradient-to-t from-background from-20% via-background/92 to-transparent sm:h-64 lg:h-72"
        aria-hidden
      />
    </section>
  );
}