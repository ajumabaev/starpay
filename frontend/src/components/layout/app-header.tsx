"use client";

import { SidebarSimple } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";
import {
  CatalogHeaderPill,
  isCatalogListPath,
} from "@/components/layout/catalog-header-tabs";
import { useAppShellChrome } from "@/components/layout/app-shell-chrome-context";
import { StarsMark } from "@/components/icons/stars-mark";
import { LocalizedLink } from "@/components/ui/localized-link";
import { HeaderProfileControl } from "@/components/layout/header-profile-control";
import { cn } from "@/lib/cn";
import { formatCrypto } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { useHeaderTitleState } from "@/lib/hooks/use-page-header-title";
import { resolveAppHeaderTitle } from "@/lib/route-titles";
import { warmRouteData } from "@/lib/warm-app-data";
import { Skeleton } from "@/components/ui/skeleton";
import { isBodyScrollLocked } from "@/lib/body-scroll-lock";

const HEADER_SCROLL_RANGE_PX = 150;

function displayNameFromAuth(user: {
  telegram_first_name?: string;
  telegram_username?: string;
} | null): string {
  const fromMe = (user?.telegram_first_name || "").trim();
  if (fromMe) return fromMe;
  if (typeof window !== "undefined") {
    const tg = window.Telegram?.WebApp?.initDataUnsafe?.user;
    const first = (tg?.first_name || "").trim();
    if (first) return first;
  }
  const uname = (user?.telegram_username || "").trim();
  return uname || "User";
}

function BalanceControl({
  user,
  locale,
  available,
  label,
}: {
  user: ReturnType<typeof useAuth>["user"];
  locale: ReturnType<typeof useAuth>["locale"];
  available: string;
  label: string;
}) {
  // Guests (open web, signed out) get no balance pill at all — the auth gate owns sign-in.
  if (!user && !isTelegramMiniApp()) return null;

  const pillClass = cn(
    "flex h-[var(--header-control-size)] min-w-[4.5rem] max-w-[9.5rem] shrink-0",
    "items-center justify-center overflow-hidden rounded-full bg-balance",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
  );

  return (
    <LocalizedLink
      href="/balance"
      prefetch
      data-onboard="header-balance"
      onPointerEnter={() => warmRouteData("/balance", { locale, userId: user?.id })}
      onFocus={() => warmRouteData("/balance", { locale, userId: user?.id })}
      className={pillClass}
      aria-label={label}
    >
      <span className="flex min-w-0 items-center gap-1.5 px-3 text-[13px] font-semibold leading-none text-foreground">
        <span className="truncate tabular-nums">{formatCrypto(available)}</span>
        <StarsMark className="h-4 w-4 shrink-0" />
      </span>
    </LocalizedLink>
  );
}

export function AppHeader() {
  const pathname = usePathname() || "/";
  const path = stripLocale(pathname);
  const { user, locale, photoUrl, photoThumbUrl, initDataPhotoUrl, telegramPhotoUrl, publicConfig } =
    useAuth();
  const headerAvatarUrl = initDataPhotoUrl ?? photoThumbUrl ?? photoUrl;
  const t = dictionaries[locale];
  const { desktopSidebar, sidebarExpanded, onSidebarToggle } = useAppShellChrome();
  const routeTitle = resolveAppHeaderTitle(pathname, t);
  const titleState = useHeaderTitleState();
  const shopHomeTitle =
    desktopSidebar && (path === "/shop" || path === "/") ? t.navMain : routeTitle;
  const title = titleState.mode === "title" ? titleState.title : shopHomeTitle;
  const titleLoading = titleState.mode === "loading";
  const { data: rewards } = useRewardsBalance(Boolean(user));
  const available = rewards?.available ?? user?.reward_stars ?? "0";
  const name = displayNameFromAuth(user);
  const nftEnabled = Boolean(publicConfig?.nft_inventory_enabled);
  const showCatalogPill = isCatalogListPath(path) && nftEnabled;
  const headerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;

    const scrollRoot =
      desktopSidebar && typeof document !== "undefined"
        ? document.getElementById("app-chrome-scroll")
        : null;

    const sync = () => {
      // Soft lock keeps scrollY; hard-fixed lock used to zero it — skip either way.
      if (isBodyScrollLocked()) return;
      const y = scrollRoot
        ? scrollRoot.scrollTop
        : window.scrollY || document.documentElement.scrollTop || 0;
      const progress = Math.min(Math.max(y / HEADER_SCROLL_RANGE_PX, 0), 1);
      header.style.setProperty("--header-scroll-progress", String(progress));
    };

    sync();
    const scrollTarget: HTMLElement | Window = scrollRoot ?? window;
    scrollTarget.addEventListener("scroll", sync, { passive: true });
    const resizeObserver = new ResizeObserver(() => sync());
    resizeObserver.observe(document.documentElement);
    if (scrollRoot) resizeObserver.observe(scrollRoot);
    const viewport = window.visualViewport;
    viewport?.addEventListener("resize", sync);
    return () => {
      scrollTarget.removeEventListener("scroll", sync);
      resizeObserver.disconnect();
      viewport?.removeEventListener("resize", sync);
    };
  }, [desktopSidebar, pathname]);

  const titleNode = titleLoading ? (
    <Skeleton className="h-5 w-28 rounded-full" />
  ) : (
    <h1 className="truncate text-base font-semibold tracking-tight text-foreground lg:text-lg">
      {title}
    </h1>
  );

  return (
    <header
      ref={headerRef}
      className={cn(
        "starpay-header-scroll-bg z-40 flex w-full shrink-0 flex-col",
        desktopSidebar
          ? "lg:sticky lg:top-0 max-lg:starpay-fixed-frame max-lg:fixed max-lg:top-0"
          : "starpay-fixed-frame fixed top-0",
      )}
    >
      <div
        className={cn(
          "relative mx-auto flex h-[var(--header-height)] w-full max-w-[var(--header-max-width)] items-center justify-between gap-2 px-[var(--space-page-x)]",
        )}
      >
        {desktopSidebar ? (
          <>
            <div className="flex min-w-0 flex-1 basis-0 items-center justify-start gap-2">
              <button
                type="button"
                className={cn(
                  "inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full",
                  "text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                )}
                onClick={onSidebarToggle}
                aria-controls="starpay-app-sidebar"
                aria-expanded={sidebarExpanded}
                aria-label={sidebarExpanded ? t.appSidebarClose : t.appSidebarOpen}
              >
                <SidebarSimple size={22} weight="regular" aria-hidden />
              </button>
              {titleNode}
            </div>
            {showCatalogPill ? (
              <div className="absolute left-1/2 top-1/2 z-10 -translate-x-1/2 -translate-y-1/2">
                <CatalogHeaderPill />
              </div>
            ) : null}
            <div className="flex min-w-0 flex-1 basis-0 items-center justify-end gap-2">
              <BalanceControl
                user={user}
                locale={locale}
                available={available}
                label={t.balanceTitle}
              />
              <HeaderProfileControl
                photoUrl={headerAvatarUrl}
                fallbackPhotoUrl={telegramPhotoUrl}
                name={name}
                label={t.profileTitle}
              />
            </div>
          </>
        ) : (
          <>
            <HeaderProfileControl
              photoUrl={headerAvatarUrl}
              fallbackPhotoUrl={telegramPhotoUrl}
              name={name}
              label={t.profileTitle}
            />

            {showCatalogPill ? (
              <div className="absolute left-1/2 top-1/2 z-10 -translate-x-1/2 -translate-y-1/2">
                <CatalogHeaderPill />
              </div>
            ) : titleLoading ? (
              <div className="pointer-events-none absolute left-1/2 top-1/2 z-10 -translate-x-1/2 -translate-y-1/2">
                <Skeleton className="h-5 w-28 rounded-full" />
              </div>
            ) : (
              <h1 className="pointer-events-none absolute left-1/2 max-w-[45vw] -translate-x-1/2 truncate text-center text-base font-semibold tracking-tight text-foreground">
                {title}
              </h1>
            )}

            <BalanceControl
              user={user}
              locale={locale}
              available={available}
              label={t.balanceTitle}
            />
          </>
        )}
      </div>
    </header>
  );
}