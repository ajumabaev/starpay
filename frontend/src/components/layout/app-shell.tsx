"use client";

import dynamic from "next/dynamic";
import { useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import { usePathname } from "next/navigation";

import { AppHeader } from "@/components/layout/app-header";
import { AppSidebar } from "@/components/layout/app-sidebar";
import {
  AppShellChromeProvider,
} from "@/components/layout/app-shell-chrome-context";
import { BottomCtaBarProvider } from "@/components/layout/bottom-cta-bar";
import { DesktopMainBottomCta } from "@/components/layout/desktop-main-bottom-cta";
import { MobileBottomNav } from "@/components/layout/mobile-bottom-nav";
import { ScrollToTopOnNavigate } from "@/components/scroll-to-top-on-navigate";
import { TelegramBackButton } from "@/components/telegram-back-button";

// Non-critical overlays and background warmup — code-split out of the initial /shop chunk.
const ChannelSubscribeSheet = dynamic(
  () => import("@/components/shared/channel-subscribe-sheet").then((m) => m.ChannelSubscribeSheet),
  { ssr: false },
);
const OnboardingProvider = dynamic(
  () => import("@/components/onboarding/onboarding-provider").then((m) => m.OnboardingProvider),
  { ssr: false },
);
const PrizeWeekWinToast = dynamic(
  () => import("@/components/prize-week-win-toast").then((m) => m.PrizeWeekWinToast),
  { ssr: false },
);
const PaymentMethodSheet = dynamic(
  () => import("@/components/payments/payment-method-sheet").then((m) => m.PaymentMethodSheet),
  { ssr: false },
);
const RouteWarmup = dynamic(
  () => import("@/components/route-warmup").then((m) => m.RouteWarmup),
  { ssr: false },
);
import { cn } from "@/lib/cn";
import type { Locale } from "@/lib/i18n/locale";
import { stripLocale } from "@/lib/i18n/locale";
import { useBottomCtaState } from "@/lib/hooks/use-bottom-cta";
import { isAppSidebarIconMode } from "@/lib/app-sidebar";
import { useAppSidebarState } from "@/lib/hooks/use-app-sidebar-state";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import {
  getGiveawayEntryDockActive,
  subscribeGiveawayEntryDock,
} from "@/lib/giveaway-entry-dock-store";
const ORDERS_LIST = new Set(["/orders", "/orders/all", "/orders/completed", "/orders/cancelled"]);

function needsBottomClearance(pathname: string, hasPageCta: boolean): boolean {
  if (hasPageCta) return true;
  if (pathname === "/shop") return true;
  if (pathname === "/stars" || pathname === "/premium") return true;
  if (pathname === "/gifts" || pathname.startsWith("/gifts/")) return true;
  if (pathname.startsWith("/rewards/spend-gifts")) return true;
  if (pathname === "/nfts" || pathname.startsWith("/nfts/")) return true;
  if (pathname === "/inventory" || pathname.startsWith("/inventory/")) return true;
  if (ORDERS_LIST.has(pathname)) return true;
  if (pathname === "/rating") return true;
  if (pathname === "/tasks" || pathname.startsWith("/tasks/")) return true;
  // Pay / success keep room for the copy/pay CTA while the order awaits payment.
  if (/^\/orders\/[^/]+\/(pay|success)\/?$/.test(pathname)) return true;
  if (/^\/subscriptions\/orders\/[^/]+\/pay\/?$/.test(pathname)) return true;
  if (/^\/balance\/topup\/[^/]+\/pay\/?$/.test(pathname)) return true;
  if (pathname === "/subscriptions") return true;
  return false;
}

/** Persistent SPA chrome — stays mounted across client navigations. */
export function AppShell({
  children,
  initialLanguage: _initialLanguage,
}: {
  children: ReactNode;
  initialLanguage: Locale;
}) {
  const pathname = stripLocale(usePathname() || "/");
  const pageCta = useBottomCtaState();
  const browserDesktop = useBrowserDesktopShell();
  const sidebar = useAppSidebarState(browserDesktop);
  const giveawayEntryDock = useSyncExternalStore(
    subscribeGiveawayEntryDock,
    getGiveawayEntryDockActive,
    () => false,
  );
  const bottomPad = needsBottomClearance(pathname, Boolean(pageCta));
  const giveawayDetailPath = /^\/tasks\/giveaways\/[^/]+$/.test(pathname);

  const resolvedOffset =
    sidebar.enabled && (sidebar.open || sidebar.desktop) ? `${sidebar.width}px` : "0px";
  const bootOffset = "var(--sidebar-boot-offset, 0px)";

  return (
    <AppShellChromeProvider
      value={{
        desktopSidebar: sidebar.enabled,
        sidebarOpen: sidebar.open,
        sidebarExpanded:
          sidebar.enabled &&
          (sidebar.desktop
            ? !isAppSidebarIconMode(sidebar.width)
            : sidebar.open),
        onSidebarToggle: sidebar.toggle,
      }}
    >
      <BottomCtaBarProvider>
      <div className="starpay-app-shell flex min-h-dvh min-w-0 bg-background lg:h-dvh lg:overflow-hidden">
        <RouteWarmup />
        <ScrollToTopOnNavigate />
        <TelegramBackButton />
        {sidebar.enabled ? (
          <AppSidebar
            open={sidebar.open}
            width={sidebar.width}
            ready={sidebar.ready}
            onWidthChange={sidebar.onWidthChange}
            onCommitWidth={sidebar.commitWidth}
            onClose={sidebar.close}
          />
        ) : null}
        <OnboardingProvider />
        <PrizeWeekWinToast />
        <ChannelSubscribeSheet />
        <PaymentMethodSheet />
        <div
          className={cn(
            "flex min-w-0 flex-1 flex-col lg:min-h-0 lg:pl-[var(--sidebar-offset)]",
          )}
          suppressHydrationWarning
          style={
            {
              "--sidebar-offset": sidebar.ready ? resolvedOffset : bootOffset,
            } as CSSProperties
          }
        >
          <div
            id="app-chrome-scroll"
            className={cn(
              "flex min-w-0 flex-1 flex-col",
              sidebar.enabled && "lg:min-h-0 lg:overflow-x-clip lg:overflow-y-auto",
            )}
          >
            <AppHeader />
            <div
              className={cn(
                "flex min-w-0 flex-1 flex-col",
                sidebar.enabled ? "max-lg:pt-[var(--mobile-top-clearance)]" : "pt-[var(--mobile-top-clearance)]",
                bottomPad &&
                  !giveawayEntryDock &&
                  "max-lg:pb-[var(--mobile-bottom-clearance)]",
                giveawayDetailPath &&
                  giveawayEntryDock &&
                  "max-lg:pb-[var(--giveaway-entry-dock-clearance,var(--mobile-bottom-clearance))]",
              )}
            >
              <main id="app-main" className="flex min-h-0 flex-1 flex-col">
                {children}
                <DesktopMainBottomCta />
              </main>
            </div>
          </div>
        </div>
        <MobileBottomNav />
      </div>
      </BottomCtaBarProvider>
    </AppShellChromeProvider>
  );
}