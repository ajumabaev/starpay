type TelegramWebApp = NonNullable<NonNullable<typeof window.Telegram>["WebApp"]>;

export function getTelegramWebApp(): TelegramWebApp | null {
  if (typeof window === "undefined") return null;
  return window.Telegram?.WebApp ?? null;
}

export function tgVersionAtLeast(webApp: TelegramWebApp | null | undefined, version: string): boolean {
  if (!webApp) return false;
  try {
    return webApp.isVersionAtLeast?.(version) === true;
  } catch {
    return false;
  }
}

/** Bot API 7.7+ — call at most once; repeating it retriggers viewportChanged forever. */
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

/** Bot API 8.0+ — no-op (and no warn) on older clients. */
let fullscreenRequested = false;

export function tgRequestFullscreen(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  if (!tgVersionAtLeast(webApp, "8.0") || fullscreenRequested) return;
  try {
    if (!webApp?.isFullscreen) {
      webApp?.requestFullscreen?.();
      fullscreenRequested = true;
    }
  } catch {
    // ignore
  }
}

/** Sync Telegram safe-area insets into CSS vars for fullscreen top/bottom padding. */
export function syncTelegramSafeArea(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  if (!webApp || typeof document === "undefined") return;
  const anyTg = webApp as TelegramWebApp & {
    safeAreaInset?: { top?: number; bottom?: number; left?: number; right?: number };
    contentSafeAreaInset?: { top?: number; bottom?: number; left?: number; right?: number };
  };
  const sa = anyTg.safeAreaInset || {};
  const csa = anyTg.contentSafeAreaInset || {};
  const root = document.documentElement;
  root.style.setProperty("--tg-safe-top", `${Number(sa.top) || 0}px`);
  root.style.setProperty("--tg-safe-bottom", `${Number(sa.bottom) || 0}px`);
  root.style.setProperty("--tg-content-safe-top", `${Number(csa.top) || 0}px`);
  root.style.setProperty("--tg-content-safe-bottom", `${Number(csa.bottom) || 0}px`);
}

export function lockTelegramViewport(webApp: TelegramWebApp | null | undefined = getTelegramWebApp()) {
  if (!webApp) return;
  try {
    webApp.ready?.();
    webApp.expand?.();
  } catch {
    // ignore
  }
  syncTelegramSafeArea(webApp);
  tgDisableVerticalSwipes(webApp);
  tgRequestFullscreen(webApp);
}
