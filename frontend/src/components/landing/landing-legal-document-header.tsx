"use client";

import { X } from "@phosphor-icons/react";
import { useRouter } from "next/navigation";
import { useRef } from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { LocalizedLink } from "@/components/ui/localized-link";
import { landingContainerClass, LANDING_HEADER_HEIGHT_PX } from "@/components/landing/landing-layout";
import { cn } from "@/lib/cn";
import { type Locale } from "@/lib/i18n";
import { useLandingHeaderScroll } from "@/lib/use-landing-header-scroll";

const legalCloseButtonClassName = cn(
  "inline-grid size-10 shrink-0 place-items-center rounded-full text-foreground",
  "hover:bg-surface-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
);

export function LandingLegalDocumentHeader({
  locale,
  homeAria,
  closeLabel,
  className,
}: {
  locale: Locale;
  homeAria: string;
  closeLabel: string;
  className?: string;
}) {
  const router = useRouter();
  const headerRef = useRef<HTMLElement>(null);
  const { hidden } = useLandingHeaderScroll(headerRef);

  const close = () => {
    router.replace(`/${locale}`);
  };

  return (
    <header
      ref={headerRef}
      className={cn(
        "landing-header-scroll-bg fixed inset-x-0 top-0 z-50",
        "motion-reduce:transition-none",
        hidden && "landing-header-is-hidden -translate-y-full",
        className,
      )}
      style={{ height: LANDING_HEADER_HEIGHT_PX }}
    >
      <div className={cn(landingContainerClass, "flex h-full items-center justify-between gap-3")}>
        <LocalizedLink
          href="/"
          prefetch
          className="flex w-fit items-center rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label={homeAria}
        >
          <StarPayLogo className="h-9 w-9" />
        </LocalizedLink>
        <button type="button" className={legalCloseButtonClassName} aria-label={closeLabel} onClick={close}>
          <X size={22} weight="bold" aria-hidden />
        </button>
      </div>
    </header>
  );
}