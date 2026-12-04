type TelegramWebApp = NonNullable<NonNullable<typeof window.Telegram>["WebApp"]>;

export function getTelegramWebApp(): TelegramWebApp | null {
  if (typeof window === "undefined") return null;
  return window.Telegram?.WebApp ?? null;
}

/**
 * False when the boot loader decided this page cannot be a Mini App and skipped
 * telegram-web-app.js — callers must not poll for a script that will never arrive.
 */
export function telegramLaunchExpected(): boolean {
  if (typeof window === "undefined") return false;
  return window.__starpayTg !== false;
}

/** True when the page runs inside Telegram with a signed initData payload (mini app). */
export function isTelegramMiniApp(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()): boolean {
  if (!webApp) return false;
  return Boolean(String(webApp.initData || "").trim());
}

export function tgVersionAtLeast(webApp: TelegramWebApp | null | undefined, version: string): boolean {
  if (!webApp) return false;
  try {
    return webApp.isVersionAtLeast?.(version) === true;
  } catch {
    return false;
  }
}

/** Bot API 7.7+ — lock the initial compact viewport against expand/minimize swipes. */
let verticalSwipesDisabled = false;

export function tgDisableVerticalSwipes(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  if (!tgVersionAtLeast(webApp, "7.7") || verticalSwipesDisabled) return;
  try {
    webApp?.disableVerticalSwipes?.();
    verticalSwipesDisabled = true;
  } catch {
    // ignore
  }
}

/** Bot API 8.0+ — leave fullscreen if a previous session enabled it. */
export function tgExitFullscreen(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  if (!tgVersionAtLeast(webApp, "8.0") || !webApp?.isFullscreen) return;
  try {
    webApp.exitFullscreen?.();
  } catch {
    // ignore
  }
}

/** Sync Telegram safe-area insets into CSS vars (bottom only — native header owns top). */
export function syncTelegramSafeArea(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  if (!webApp || typeof document === "undefined") return;
  const anyTg = webApp as TelegramWebApp & {
    safeAreaInset?: { top?: number; bottom?: number; left?: number; right?: number };
    contentSafeAreaInset?: { top?: number; bottom?: number; left?: number; right?: number };
  };
  const sa = anyTg.safeAreaInset || {};
  const csa = anyTg.contentSafeAreaInset || {};
  const root = document.documentElement;
  root.style.setProperty("--tg-safe-bottom", `${Number(sa.bottom) || 0}px`);
  root.style.setProperty("--tg-content-safe-bottom", `${Number(csa.bottom) || 0}px`);
}

export function configureTelegramCompactViewport(
  webApp: TelegramWebApp | null | undefined = getTelegramWebApp(),
) {
  if (!webApp) return;
  try {
    webApp.ready?.();
  } catch {
    // ignore
  }
  syncTelegramSafeArea(webApp);
  tgDisableVerticalSwipes(webApp);
  tgExitFullscreen(webApp);
}

/** @deprecated Use configureTelegramCompactViewport — kept for any leftover imports. */
export function lockTelegramViewport(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  configureTelegramCompactViewport(webApp);
}
