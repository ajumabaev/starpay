import { resolveEffectiveTheme, type AppThemeMode, type EffectiveTheme } from "@/lib/app-theme";
import { configureTelegramCompactViewport, isTelegramMiniApp, syncTelegramSafeArea } from "@/lib/telegram-webapp";

const TELEGRAM_CHROME: Record<EffectiveTheme, { header: string; background: string; bottomBar: string }> = {
  dark: { header: "#080808", background: "#080808", bottomBar: "#080808" },
  light: { header: "#f4f3ef", background: "#f4f3ef", bottomBar: "#ffffff" },
};

export function syncTelegramThemeChrome(effective: EffectiveTheme): void {
  if (typeof window === "undefined") return;
  const webApp = window.Telegram?.WebApp;
  if (!webApp || !isTelegramMiniApp(webApp)) return;
  const colors = TELEGRAM_CHROME[effective];
  try {
    webApp.setHeaderColor?.(colors.header);
    webApp.setBackgroundColor?.(colors.background);
    webApp.setBottomBarColor?.(colors.bottomBar);
    configureTelegramCompactViewport(webApp);
    syncTelegramSafeArea(webApp);
  } catch {
    // Older Telegram clients may expose only part of the WebApp API.
  }
}

export function syncTelegramThemeChromeForPreference(preference: AppThemeMode): EffectiveTheme {
  const effective = resolveEffectiveTheme(preference);
  syncTelegramThemeChrome(effective);
  return effective;
}