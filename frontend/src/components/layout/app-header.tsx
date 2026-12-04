"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { isShopProtectedPath } from "@/lib/shop-protected-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";
import {
  CatalogHeaderPill,
  isCatalogListPath,
} from "@/components/layout/catalog-header-tabs";
import { StarsMark } from "@/components/icons/stars-mark";
import { LocalizedLink } from "@/components/ui/localized-link";
import { UserAvatar } from "@/components/ui/user-avatar";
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

export function AppHeader() {
  const pathname = usePathname() || "/";
  const path = stripLocale(pathname);
  const { user, locale, photoUrl, sessionRestorePending } = useAuth();
  const { openSignIn } = useTelegramSignIn();
  const t = dictionaries[locale];
  const routeTitle = resolveAppHeaderTitle(pathname, t);
  const titleState = useHeaderTitleState();
  const title = titleState.mode === "title" ? titleState.title : routeTitle;
  const titleLoading = titleState.mode === "loading";
  const { data: rewards } = useRewardsBalance(Boolean(user));
  const available = rewards?.available ?? user?.reward_stars ?? "0";
  const name = displayNameFromAuth(user);
  const showCatalogPill = isCatalogListPath(path);
  const headerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;

    const sync = () => {
      // Soft lock keeps scrollY; hard-fixed lock used to zero it — skip either way.
      if (isBodyScrollLocked()) return;
      const y = window.scrollY || document.documentElement.scrollTop || 0;
      const progress = Math.min(Math.max(y / HEADER_SCROLL_RANGE_PX, 0), 1);
      header.style.setProperty("--header-scroll-progress", String(progress));
    };

    sync();
    window.addEventListener("scroll", sync, { passive: true });
    const resizeObserver = new ResizeObserver(() => sync());
    resizeObserver.observe(document.documentElement);
    const viewport = window.visualViewport;
    viewport?.addEventListener("resize", sync);
    return () => {
      window.removeEventListener("scroll", sync);
      resizeObserver.disconnect();
      viewport?.removeEventListener("resize", sync);
    };
  }, [pathname]);

  return (
    <header
      ref={headerRef}
      className={cn(
        "starpay-fixed-frame starpay-header-scroll-bg fixed top-0 z-40 flex w-full shrink-0 flex-col",
      )}
    >
      <div
        className={cn(
          "relative flex h-[var(--header-height)] w-full items-center justify-between gap-2 px-[var(--space-page-x)]",
        )}
      >
        {user || isTelegramMiniApp() ? (
          <LocalizedLink
            href="/profile"
            prefetch
            data-onboard="header-profile"
            className={cn(
              "flex h-[var(--header-control-size)] w-[var(--header-control-size)] shrink-0",
              "items-center justify-center overflow-hidden rounded-full",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
            aria-label={t.profileTitle}
          >
            <UserAvatar photoUrl={photoUrl} name={name} className="h-full w-full rounded-full" />
          </LocalizedLink>
        ) : (
          <button
            type="button"
            data-onboard="header-profile"
            className={cn(
              "flex h-[var(--header-control-size)] w-[var(--header-control-size)] shrink-0",
              "items-center justify-center overflow-hidden rounded-full bg-surface",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
            aria-label={t.profileTitle}
            onClick={() => {
              if (!sessionRestorePending) openSignIn({ blocking: true });
            }}
          >
            <UserAvatar photoUrl={null} name="" className="h-full w-full rounded-full" />
          </button>
        )}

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

        {user || isTelegramMiniApp() ? (
          <LocalizedLink
            href="/balance"
            prefetch
            data-onboard="header-balance"
            onPointerEnter={() => warmRouteData("/balance", { locale, userId: user?.id })}
            onFocus={() => warmRouteData("/balance", { locale, userId: user?.id })}
            className={cn(
              "flex h-[var(--header-control-size)] min-w-[4.5rem] max-w-[9.5rem] shrink-0",
              "items-center justify-center overflow-hidden rounded-full bg-balance",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
            aria-label={t.balanceTitle}
          >
            <span className="flex min-w-0 items-center gap-1.5 px-3 text-[13px] font-semibold leading-none text-foreground">
              <span className="truncate tabular-nums">{formatCrypto(available)}</span>
              <StarsMark className="h-4 w-4 shrink-0" />
            </span>
          </LocalizedLink>
        ) : (
          <button
            type="button"
            data-onboard="header-balance"
            className={cn(
              "flex h-[var(--header-control-size)] min-w-[4.5rem] max-w-[9.5rem] shrink-0",
              "items-center justify-center overflow-hidden rounded-full bg-balance",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            )}
            aria-label={t.balanceTitle}
            onClick={() => {
              if (sessionRestorePending) return;
              openSignIn({ blocking: isShopProtectedPath("/balance") });
            }}
          >
            <span className="flex min-w-0 items-center gap-1.5 px-3 text-[13px] font-semibold leading-none text-foreground">
              <span className="truncate tabular-nums">0</span>
              <StarsMark className="h-4 w-4 shrink-0" />
            </span>
          </button>
        )}
      </div>
    </header>
  );
}
