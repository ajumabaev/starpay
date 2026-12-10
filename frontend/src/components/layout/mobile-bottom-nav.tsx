"use client";

import { usePathname } from "next/navigation";
import { useSyncExternalStore, type ReactNode } from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { useBottomCtaBarModel, useBottomCtaHidden } from "@/components/layout/bottom-cta-bar";
import { LocalizedLink } from "@/components/ui/localized-link";
import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { isShopProtectedPath } from "@/lib/shop-protected-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { getActiveOverlayHidesNav, subscribeOverlay } from "@/lib/overlay-store";
import { useVirtualKeyboardOpen } from "@/lib/hooks/use-virtual-keyboard";
import { warmRouteData } from "@/lib/warm-app-data";
import { APP_PRIMARY_NAV } from "@/lib/app-nav";
import {
  getGiveawayEntryDockActive,
  subscribeGiveawayEntryDock,
} from "@/lib/giveaway-entry-dock-store";

/** Default home / gifts(+nfts) / rating / tasks chrome — nowhere else. */
function isGiveawayDetailPath(pathname: string): boolean {
  return /^\/tasks\/giveaways\/[^/]+$/.test(pathname);
}

function isDefaultNavPath(pathname: string): boolean {
  return (
    pathname === "/shop" ||
    pathname === "/gifts" ||
    pathname.startsWith("/gifts/") ||
    pathname === "/nfts" ||
    pathname.startsWith("/nfts/") ||
    pathname === "/rating" ||
    pathname === "/tasks" ||
    pathname.startsWith("/tasks/")
  );
}

function useNavHidden() {
  const overlay = useSyncExternalStore(
    subscribeOverlay,
    () => getActiveOverlayHidesNav(),
    () => false,
  );
  const keyboard = useVirtualKeyboardOpen();
  return overlay || keyboard;
}

function NavCtaFrame({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  const hidden = useNavHidden();
  if (hidden) return null;
  return (
    <nav
      className={cn(
        "starpay-fixed-frame fixed z-40 shrink-0 lg:hidden",
        "starpay-keyboard-hide",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
      )}
      aria-label={label}
    >
      {children}
    </nav>
  );
}

function DefaultNav({ pathname }: { pathname: string }) {
  const { locale, user } = useAuth();
  const { openSignIn } = useTelegramSignIn();
  const t = dictionaries[locale];
  const hidden = useNavHidden();
  const browserDesktop = useBrowserDesktopShell();
  if (hidden || browserDesktop) return null;

  const guest = !user && !isTelegramMiniApp();

  return (
    <nav
      data-onboard="nav-bar"
      className={cn(
        "starpay-fixed-frame starpay-keyboard-hide fixed z-40 shrink-0 lg:hidden",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
        "rounded-full border-t border-border-subtle bg-header shadow-[var(--nav-float-shadow)]",
      )}
      aria-label="Mobile navigation"
      style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
    >
      <ul className="grid h-[var(--mobile-bottom-nav-height)] w-full grid-cols-4 gap-0.5 p-0.5">
        {APP_PRIMARY_NAV.map((item) => {
          const isActive = item.match(pathname);
          const itemClassName = cn(
            "flex h-full w-full flex-col items-center justify-center gap-0.5 rounded-full px-1",
            "transition-colors",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            isActive
              ? "bg-nav-active text-foreground"
              : "text-muted-foreground hover:bg-surface-hover/60 hover:text-foreground",
          );

          const content = (
            <>
              {item.brand ? (
                <StarPayLogo className="h-[22px] w-[22px]" />
              ) : item.Icon ? (
                <item.Icon size={22} weight={isActive ? "fill" : "regular"} aria-hidden />
              ) : null}
              <span className="max-w-full truncate text-[0.625rem] font-medium leading-none">
                {t[item.labelKey]}
              </span>
            </>
          );

          return (
            <li key={item.id} className="min-w-0">
              {guest && isShopProtectedPath(item.href) ? (
                // Signed-out visitors get the same tab, but as a button — no URL to open or share.
                <button type="button" className={itemClassName} onClick={() => openSignIn({ blocking: true })}>
                  {content}
                </button>
              ) : (
                <LocalizedLink
                  href={item.href}
                  prefetch
                  className={itemClassName}
                  aria-current={isActive ? "page" : undefined}
                  onPointerEnter={() => warmRouteData(item.href, { locale, userId: user?.id })}
                  onFocus={() => warmRouteData(item.href, { locale, userId: user?.id })}
                >
                  {content}
                </LocalizedLink>
              )}
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function MobileBottomNav() {
  const pathname = stripLocale(usePathname());
  const browserDesktop = useBrowserDesktopShell();
  const ctaHidden = useBottomCtaHidden();
  const bar = useBottomCtaBarModel();
  const giveawayDock = useSyncExternalStore(
    subscribeGiveawayEntryDock,
    getGiveawayEntryDockActive,
    () => false,
  );

  if (browserDesktop) return null;

  if (giveawayDock || isGiveawayDetailPath(pathname)) return null;

  if (bar && !ctaHidden) {
    return <NavCtaFrame label={bar.label}>{bar.content}</NavCtaFrame>;
  }

  if (!isDefaultNavPath(pathname)) return null;

  return <DefaultNav pathname={pathname} />;
}