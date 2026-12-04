"use client";

import { useEffect, useSyncExternalStore } from "react";

import { useLocaleContext } from "@/components/locale-provider";
import { StatusPage } from "@/components/status-page";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

function subscribeNever(): () => void {
  return () => undefined;
}

/**
 * Unknown route. Open web: a real 404 page. Telegram Mini App: no dead ends — straight back home.
 * The server snapshot is `false`, so the SSR'd 404 matches hydration; the client snapshot flips
 * before paint inside Telegram.
 */
export function NotFoundView() {
  const { locale } = useLocaleContext();
  const router = useLocalizedRouter();
  const miniApp = useSyncExternalStore(subscribeNever, () => isTelegramMiniApp(), () => false);

  useEffect(() => {
    if (miniApp) router.replace("/shop");
  }, [miniApp, router]);

  if (miniApp) return null;
  return <StatusPage kind="not_found" locale={locale} />;
}