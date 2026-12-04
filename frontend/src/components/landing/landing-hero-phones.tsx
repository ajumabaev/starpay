"use client";

import Image from "next/image";

import { cn } from "@/lib/cn";

type PhoneVariant = "center" | "left" | "right";

const PHONE_SCREEN_SRC: Record<PhoneVariant, string> = {
  center: "/landing/1.jpg",
  left: "/landing/2.jpg",
  right: "/landing/3.jpg",
};

/** Whole mockup frame (bezel + screen), design size 370×738 px. */
const PHONE_MOCKUP_ASPECT = "aspect-[370/738]";

const phoneSlotClass = "min-w-0 flex-[1_1_0] basis-0";

const phoneInnerWidthClass =
  "mx-auto w-full max-w-[min(370px,88vw)] md:max-w-[min(370px,100%)]";

function LandingPhoneMockup({
  variant,
  className,
  imageAlt,
}: {
  variant: PhoneVariant;
  className?: string;
  imageAlt: string;
}) {
  return (
    <div
      className={cn(
        "landing-phone relative flex w-full min-w-0 flex-col rounded-[54px] p-[9px]",
        PHONE_MOCKUP_ASPECT,
        "bg-gradient-to-br from-[#60606b] via-[#26262e] to-[#70707c]",
        "shadow-[inset_0_0_0_1px_rgba(255,255,255,0.17),0_34px_90px_rgba(0,0,0,0.65)]",
        variant === "center" &&
          "shadow-[inset_0_0_0_1px_rgba(255,255,255,0.17),0_50px_130px_-20px_color-mix(in_srgb,var(--primary)_40%,transparent),0_34px_90px_rgba(0,0,0,0.65)]",
        className,
      )}
      data-landing-phone={variant}
    >
      <div
        className={cn(
          "relative min-h-0 w-full flex-1 overflow-hidden rounded-[46px] bg-black shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]",
        )}
      >
        <span
          className="pointer-events-none absolute left-1/2 top-[9px] z-[5] h-[27px] w-[97px] -translate-x-1/2 rounded-full bg-black shadow-[0_0_0_1px_rgba(255,255,255,0.05)]"
          aria-hidden
        >
          <span
            className="absolute right-[9px] top-1/2 size-[9px] -translate-y-1/2 rounded-full bg-[radial-gradient(circle_at_34%_30%,#33415c,#05070c_62%)] shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.16)]"
            aria-hidden
          />
        </span>
        <Image
          src={PHONE_SCREEN_SRC[variant]}
          alt={imageAlt}
          fill
          className="object-cover object-top"
          sizes="(max-width: 640px) 88vw, 370px"
          priority={variant === "center"}
        />
      </div>
    </div>
  );
}

export function LandingHeroPhones({
  imageAlts,
  className,
}: {
  imageAlts: Record<PhoneVariant, string>;
  className?: string;
}) {
  return (
    <div className={cn("relative w-full min-w-0 max-w-full overflow-x-clip", className)}>
      <div
        className={cn(
          "landing-hero-phones-stage relative w-full overflow-visible pb-16 pt-2 sm:pb-20 sm:pt-4",
          "[mask-image:linear-gradient(to_bottom,black_0%,black_38%,rgba(0,0,0,0.9)_50%,rgba(0,0,0,0.4)_66%,transparent_88%)]",
          "[-webkit-mask-image:linear-gradient(to_bottom,black_0%,black_38%,rgba(0,0,0,0.9)_50%,rgba(0,0,0,0.4)_66%,transparent_88%)]",
        )}
      >
        <div className="mx-auto box-border flex w-full min-w-0 max-w-full items-end justify-center gap-0 md:gap-8 lg:gap-10 xl:gap-12">
          <div
            className={cn(
              "hidden translate-y-14 md:flex md:translate-y-16 lg:translate-y-[4.5rem]",
              phoneSlotClass,
            )}
          >
            <div className={phoneInnerWidthClass}>
              <LandingPhoneMockup variant="left" imageAlt={imageAlts.left} />
            </div>
          </div>

          <div className={cn("flex", phoneSlotClass)}>
            <div className={phoneInnerWidthClass}>
              <LandingPhoneMockup variant="center" imageAlt={imageAlts.center} />
            </div>
          </div>

          <div
            className={cn(
              "hidden translate-y-14 md:flex md:translate-y-16 lg:translate-y-[4.5rem]",
              phoneSlotClass,
            )}
          >
            <div className={phoneInnerWidthClass}>
              <LandingPhoneMockup variant="right" imageAlt={imageAlts.right} />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}