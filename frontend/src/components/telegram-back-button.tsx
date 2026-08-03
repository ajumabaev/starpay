"use client";

import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";
import {
  findBackRoute,
  resolveRouteParams,
  type BackRouteEntry,
} from "@/lib/navigation/telegram-back-routes";
import { stripLocale } from "@/lib/i18n/locale";

/** Telegram injects WebApp before hydration, but slow clients can lag behind. */
const SDK_RETRY_MS = 150;
const SDK_MAX_ATTEMPTS = 40;
/** history.back() is async; if the URL never changed there was nothing to go back to. */
const HISTORY_FALLBACK_MS = 400;

export function TelegramBackButton() {
  const pathname = usePathname();
  const barePath = stripLocale(pathname);
  const router = useLocalizedRouter();

  const routeRef = useRef<BackRouteEntry | undefined>(undefined);
  const routerRef = useRef(router);
  routerRef.current = router;

  // Telegram opens the mini app in a fresh WebView, and a deep link or a reload
  // can land straight on a detail page. history.back() would then either do
  // nothing or leave the app, so we only use it for entries we pushed ourselves.
  const inAppDepthRef = useRef(0);
  const firstPathRef = useRef(true);
  const pendingBackRef = useRef(false);

  const syncVisibility = useCallback(() => {
    const backButton = window.Telegram?.WebApp?.BackButton;
    if (!backButton) return;
    try {
      if (routeRef.current) backButton.show();
      else backButton.hide();
    } catch {
      // Clients older than Bot API 6.1 have no back button at all.
    }
  }, []);

  useEffect(() => {
    routeRef.current = findBackRoute(barePath);
    syncVisibility();

    if (firstPathRef.current) {
      firstPathRef.current = false;
    } else if (pendingBackRef.current) {
      pendingBackRef.current = false;
      inAppDepthRef.current = Math.max(0, inAppDepthRef.current - 1);
    } else {
      inAppDepthRef.current += 1;
    }
  }, [barePath, syncVisibility]);

  // The click handler is registered once and reads the route from a ref: routing
  // churn must never leave Telegram with zero handlers for back_button_pressed.
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    let attempts = 0;
    let attached: NonNullable<typeof window.Telegram>["WebApp"]["BackButton"] | null = null;

    const goBack = (fallback: string) => {
      if (inAppDepthRef.current <= 0) {
        routerRef.current.push(fallback);
        return;
      }
      const before = `${window.location.pathname}${window.location.search}`;
      pendingBackRef.current = true;
      routerRef.current.back();
      window.setTimeout(() => {
        if (`${window.location.pathname}${window.location.search}` !== before) return;
        pendingBackRef.current = false;
        routerRef.current.push(fallback);
      }, HISTORY_FALLBACK_MS);
    };

    const handleBack = () => {
      const route = routeRef.current;
      if (!route) return;
      if (route.mode === "target") {
        routerRef.current.push(route.target);
        return;
      }
      goBack(resolveRouteParams(route.fallback, stripLocale(window.location.pathname), route.pattern));
    };

    const attach = () => {
      if (cancelled) return;
      const backButton = window.Telegram?.WebApp?.BackButton;
      if (!backButton) {
        attempts += 1;
        if (attempts <= SDK_MAX_ATTEMPTS) timer = window.setTimeout(attach, SDK_RETRY_MS);
        return;
      }
      try {
        backButton.onClick(handleBack);
        attached = backButton;
      } catch {
        return;
      }
      syncVisibility();
    };

    attach();

    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
      try {
        attached?.offClick(handleBack);
      } catch {
        // Ignore: the WebView may already be tearing down.
      }
    };
  }, [syncVisibility]);

  return null;
}
