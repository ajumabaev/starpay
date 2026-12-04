"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { AppHeader } from "@/components/layout/app-header";
import { MobileBottomNav } from "@/components/layout/mobile-bottom-nav";
import { ChannelSubscribeSheet } from "@/components/shared/channel-subscribe-sheet";
import { OnboardingProvider } from "@/components/onboarding/onboarding-provider";
import { PaymentMethodSheet } from "@/components/payments/payment-method-sheet";
import { RouteWarmup } from "@/components/route-warmup";
import { ScrollToTopOnNavigate } from "@/components/scroll-to-top-on-navigate";
import { TelegramBackButton } from "@/components/telegram-back-button";
import { cn } from "@/lib/cn";
import type { Locale } from "@/lib/i18n/locale";
import { stripLocale } from "@/lib/i18n/locale";
import { useBottomCtaState } from "@/lib/hooks/use-bottom-cta";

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
  const { user } = useAuth();
  const pageCta = useBottomCtaState();
  const bottomPad = needsBottomClearance(pathname, Boolean(pageCta));
  const bareLegal = pathname.startsWith("/legal/") && !user;

  if (bareLegal) {
    return <div className="min-h-dvh bg-background">{children}</div>;
  }

  return (
    <div className="starpay-app-shell flex flex-col bg-background">
      <RouteWarmup />
      <ScrollToTopOnNavigate />
      <TelegramBackButton />
      <AppHeader />
      <OnboardingProvider />
      <ChannelSubscribeSheet />
      <PaymentMethodSheet />
      <div
        className={cn(
          "flex min-w-0 flex-1 flex-col",
          "pt-[var(--mobile-top-clearance)]",
          bottomPad && "pb-[var(--mobile-bottom-clearance)]",
        )}
      >
        <main id="app-main" className="flex min-h-0 flex-1 flex-col">
          {children}
        </main>
      </div>
      <MobileBottomNav />
    </div>
  );
}
