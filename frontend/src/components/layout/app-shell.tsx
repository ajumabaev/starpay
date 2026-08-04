"use client";

import type { ReactNode } from "react";

import { MobileBottomNav } from "@/components/layout/mobile-bottom-nav";
import { RouteWarmup } from "@/components/route-warmup";
import { TelegramBackButton } from "@/components/telegram-back-button";
import type { Locale } from "@/lib/i18n/locale";
import { cn } from "@/lib/cn";

/** Persistent SPA chrome — stays mounted across client navigations. */
export function AppShell({
  children,
  initialLanguage: _initialLanguage,
}: {
  children: ReactNode;
  initialLanguage: Locale;
}) {
  return (
    <div className="starpay-app-shell flex flex-col bg-background">
      <RouteWarmup />
      <TelegramBackButton />
      <div
        className={cn(
          "flex min-w-0 flex-1 flex-col",
          "pt-[var(--mobile-top-clearance)]",
          "pb-[var(--mobile-bottom-clearance)]",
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
