"use client";

import { useEffect, useSyncExternalStore } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { applyDocumentTheme, isKnownThemeMode, type AppThemeMode } from "@/lib/app-theme";
import { isInstallPublicPath, isLandingPublicPath, isOfferPublicPath } from "@/lib/public-web-paths";
import {
  adoptThemePreference,
  resolveThemePreference,
  subscribeThemePreference,
} from "@/lib/theme-preference-store";
import { syncTelegramThemeChromeForPreference } from "@/lib/telegram-theme-chrome";

/** Keeps document + Telegram chrome in sync with profile / local preference. */
export function AppThemeProvider() {
  const { user } = useAuth();
  const pathname = usePathname();
  const guestLanding = !user && isLandingPublicPath(pathname);
  const offerPage = isOfferPublicPath(pathname) || isInstallPublicPath(pathname);

  const preference = useSyncExternalStore(
    subscribeThemePreference,
    () =>
      resolveThemePreference(user?.theme_mode, {
        forceSystem: guestLanding || offerPage,
      }),
    () => "system" as AppThemeMode,
  );

  useEffect(() => {
    if (user && isKnownThemeMode(user.theme_mode)) {
      adoptThemePreference(user.theme_mode);
    }
  }, [user?.id, user?.theme_mode]);

  useEffect(() => {
    applyDocumentTheme(preference);
    syncTelegramThemeChromeForPreference(preference);

    const onSystemTheme = () => {
      if (preference !== "system") return;
      applyDocumentTheme("system");
      syncTelegramThemeChromeForPreference("system");
    };

    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", onSystemTheme);
    // Telegram resets WebView chrome on its own themeChanged — re-apply profile preference.
    const onTgTheme = () => {
      applyDocumentTheme(preference);
      syncTelegramThemeChromeForPreference(preference);
    };
    window.Telegram?.WebApp.onEvent?.("themeChanged", onTgTheme);

    return () => {
      mq.removeEventListener("change", onSystemTheme);
      window.Telegram?.WebApp.offEvent?.("themeChanged", onTgTheme);
    };
  }, [preference]);

  return null;
}