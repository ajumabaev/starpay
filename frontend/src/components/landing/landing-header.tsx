"use client";

import { List, X } from "@phosphor-icons/react";
import { useCallback, useEffect, useRef, useState } from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { landingContainerClass, LANDING_HEADER_HEIGHT_PX } from "@/components/landing/landing-layout";
import { landingHeaderShopCtaClassName, landingShopCtaClassName } from "@/components/landing/landing-button-class";
import { cn } from "@/lib/cn";
import { dictionaries, type Locale } from "@/lib/i18n";
import { LANDING_SECTION_NAV, scrollToLandingId, scrollToLandingTop } from "@/components/landing/landing-nav";
import { useLandingHeaderScroll } from "@/lib/use-landing-header-scroll";

const MOBILE_NAV_BTN =
  "inline-grid size-10 place-items-center rounded-full bg-transparent text-foreground hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

export function LandingHeader({
  locale,
  shopUrl,
  className,
}: {
  locale: Locale;
  shopUrl: string;
  className?: string;
}) {
  const t = dictionaries[locale];
  const headerRef = useRef<HTMLElement>(null);
  const { hidden } = useLandingHeaderScroll(headerRef);
  const [menuOpen, setMenuOpen] = useState(false);

  const closeMenu = useCallback(() => setMenuOpen(false), []);

  const onNavTarget = useCallback(
    (targetId: string) => {
      closeMenu();
      scrollToLandingId(targetId);
    },
    [closeMenu],
  );

  useEffect(() => {
    if (!menuOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeMenu();
    };
    document.addEventListener("keydown", onKeyDown);
    document.documentElement.classList.add("starpay-scroll-locked");
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.documentElement.classList.remove("starpay-scroll-locked");
    };
  }, [menuOpen, closeMenu]);

  return (
    <>
      <header
        ref={headerRef}
        className={cn(
          "landing-header-scroll-bg fixed inset-x-0 top-0 z-50",
          "motion-reduce:transition-none",
          hidden && !menuOpen && "landing-header-is-hidden -translate-y-full",
          menuOpen && "landing-header-menu-open !translate-y-0",
          className,
        )}
        style={{ height: LANDING_HEADER_HEIGHT_PX }}
      >
        <div
          className={cn(
            landingContainerClass,
            "grid h-full grid-cols-[1fr_auto] items-center gap-3 md:grid-cols-[1fr_auto_1fr]",
          )}
        >
          <button
            type="button"
            className="flex w-fit min-w-0 items-center gap-2 rounded-lg text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => {
              closeMenu();
              scrollToLandingTop();
            }}
            aria-label={t.landingLogoAria}
          >
            <StarPayLogo className="h-9 w-9 shrink-0" />
            <span className="truncate text-[15px] font-semibold tracking-tight text-foreground">StarPay</span>
          </button>

          <nav
            className="hidden items-center justify-center gap-1.5 md:flex md:gap-2 lg:gap-2.5"
            aria-label={t.landingNavAria}
          >
            {LANDING_SECTION_NAV.map(({ key, targetId }) => (
              <button
                key={key}
                type="button"
                className="rounded-full px-2.5 py-1.5 text-[13px] font-medium text-muted-foreground hover:text-foreground sm:px-3.5"
                onClick={() => scrollToLandingId(targetId)}
              >
                {t[key]}
              </button>
            ))}
          </nav>

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              className={cn(landingHeaderShopCtaClassName, "hidden md:inline-flex")}
              onClick={() => {
                window.location.href = shopUrl;
              }}
            >
              {t.landingHeaderCta}
            </button>

            <button
              type="button"
              className={cn(MOBILE_NAV_BTN, "md:hidden")}
              aria-expanded={menuOpen}
              aria-controls="landing-mobile-menu"
              aria-label={menuOpen ? t.landingMenuClose : t.landingMenuOpen}
              onClick={() => setMenuOpen((open) => !open)}
            >
              {menuOpen ? <X className="size-5" weight="bold" aria-hidden /> : <List className="size-5" weight="bold" aria-hidden />}
            </button>
          </div>
        </div>
      </header>

      {menuOpen ? (
        <div className="fixed inset-0 z-40 md:hidden" role="presentation">
          <button
            type="button"
            className="absolute inset-0 bg-black/55"
            aria-label={t.landingMenuClose}
            onClick={closeMenu}
          />
          <div
            id="landing-mobile-menu"
            className="absolute inset-x-0 border-b border-border-subtle bg-header"
            style={{ top: LANDING_HEADER_HEIGHT_PX }}
            role="dialog"
            aria-modal="true"
            aria-label={t.landingMenuAria}
          >
            <nav className={cn(landingContainerClass, "relative z-10 flex flex-col gap-1 py-4")} aria-label={t.landingNavAria}>
              {LANDING_SECTION_NAV.map(({ key, targetId }) => (
                <button
                  key={key}
                  type="button"
                  className="rounded-full px-3 py-3.5 text-left text-base font-medium text-foreground hover:bg-surface"
                  onClick={() => onNavTarget(targetId)}
                >
                  {t[key]}
                </button>
              ))}
              <button
                type="button"
                className={cn(landingShopCtaClassName, "mt-3 w-full")}
                onClick={() => {
                  window.location.href = shopUrl;
                }}
              >
                {t.landingHeaderCta}
              </button>
            </nav>
          </div>
        </div>
      ) : null}
    </>
  );
}