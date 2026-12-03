"use client";

import { ArrowRight, CreditCard } from "@phosphor-icons/react";
import { StarIcon } from "@/components/icons/star-icon";
import { TelegramIcon } from "@/components/icons/telegram-icon";
import { landingContainerClass } from "@/components/landing/landing-layout";
import { LandingReveal, LandingRevealGroup, LandingRevealItem } from "@/components/landing/landing-reveal";
import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";

type StepGlyphId = "telegram" | "card" | "telegram-star";

const STEPS: {
  num: string;
  textKey: "landingStep1Title" | "landingStep2Title" | "landingStep3Title";
  glyph: StepGlyphId;
}[] = [
  { num: "01", textKey: "landingStep1Title", glyph: "telegram" },
  { num: "02", textKey: "landingStep2Title", glyph: "card" },
  { num: "03", textKey: "landingStep3Title", glyph: "telegram-star" },
];

/** Same 28px slot in the 64px circle; slight scale tweaks for optical weight. */
function StepGlyph({ glyph }: { glyph: StepGlyphId }) {
  const slotClass = cn(
    "inline-flex size-7 items-center justify-center",
    glyph === "telegram" && "scale-[1.02]",
    glyph === "card" && "scale-105",
    glyph === "telegram-star" && "scale-110",
  );

  return (
    <span className={slotClass}>
      {glyph === "telegram" ? (
        <TelegramIcon className="size-full" color="currentColor" />
      ) : glyph === "card" ? (
        <CreditCard className="size-full" weight="fill" aria-hidden />
      ) : (
        <StarIcon className="size-full" color="currentColor" />
      )}
    </span>
  );
}

export function LandingSteps({ locale, className }: { locale: Locale; className?: string }) {
  const t = dictionaries[locale];

  return (
    <section
      id="landing-steps"
      className={cn(
        "landing-steps flex min-h-dvh flex-col py-14 sm:py-16 lg:py-20",
        className,
      )}
    >
      <div
        className={cn(
          landingContainerClass,
          "flex min-h-0 flex-1 flex-col items-center justify-center gap-20 sm:gap-24 lg:gap-28",
        )}
      >
        <LandingReveal className="w-full">
          <h2 className="[text-wrap:balance] px-2 text-center text-2xl font-bold tracking-tight text-foreground sm:px-0 sm:text-3xl lg:text-4xl">
            {t.landingStepsTitleBefore}
            <span className="text-primary">{t.landingStepsTitleHighlight}</span>
            {t.landingStepsTitleAfter}
          </h2>
        </LandingReveal>

        <LandingRevealGroup
          as="ol"
          className="m-0 flex w-full list-none flex-col p-0 max-lg:pl-6 lg:flex-row lg:items-stretch lg:pl-0"
        >
          {STEPS.flatMap((step, index) => {
            const card = (
              <LandingRevealItem key={step.num} as="li" className="min-w-0 flex-1 basis-0 overflow-visible lg:flex lg:flex-col">
                <article
                  className={cn(
                    "relative flex w-full flex-row items-center overflow-visible rounded-2xl bg-surface py-5 pl-8 pr-5 text-left",
                    "sm:py-6 sm:pl-9 sm:pr-6",
                    "lg:h-full lg:min-h-[17.5rem] lg:flex-1 lg:flex-col lg:items-center lg:justify-center lg:px-6 lg:py-11 lg:text-center",
                  )}
                >
                  <span
                    className={cn(
                      "absolute left-0 top-1/2 z-[1] flex h-12 w-12 -translate-x-1/2 -translate-y-1/2 items-center justify-center",
                      "rounded-full bg-primary text-sm font-semibold tabular-nums text-primary-foreground ring-4 ring-surface",
                      "lg:left-1/2 lg:top-0 lg:-translate-x-1/2 lg:-translate-y-1/2",
                    )}
                    aria-hidden
                  >
                    {step.num}
                  </span>
                  <div
                    className={cn(
                      "flex min-w-0 flex-1 flex-col items-start gap-3 sm:gap-4",
                      "lg:flex-none lg:w-full lg:items-center lg:justify-center lg:gap-0",
                    )}
                  >
                    <div
                      className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary lg:mb-6 lg:h-16 lg:w-16"
                      aria-hidden
                    >
                      <StepGlyph glyph={step.glyph} />
                    </div>
                    <p className="max-w-none text-sm font-medium leading-snug text-foreground lg:max-w-[15rem] lg:text-center">
                      {t[step.textKey]}
                    </p>
                  </div>
                </article>
              </LandingRevealItem>
            );

            if (index >= STEPS.length - 1) {
              return [card];
            }

            return [
              card,
              <li
                key={`${step.num}-arrow`}
                className="flex shrink-0 list-none items-center justify-center py-3 text-primary lg:w-20 lg:py-0"
                aria-hidden
              >
                <ArrowRight weight="bold" className="size-7 rotate-90 lg:rotate-0" />
              </li>,
            ];
          })}
        </LandingRevealGroup>
      </div>
    </section>
  );
}