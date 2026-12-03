"use client";

import { useEffect } from "react";

import {
  configureTelegramCompactViewport,
  isTelegramMiniApp,
  syncTelegramSafeArea,
} from "@/lib/telegram-webapp";

const TELEGRAM_COLORS = {
  header: "#080808",
  background: "#080808",
  bottomBar: "#080808",
} as const;

/** Block pinch / gesture zoom without killing vertical scroll (Telegram only). */
function preventZoomGesture(event: Event) {
  if (!isTelegramMiniApp()) return;
  event.preventDefault();
}

function preventMultiTouchZoom(event: TouchEvent) {
  if (!isTelegramMiniApp()) return;
  if (event.touches.length > 1) event.preventDefault();
}

function preventGestureZoom(event: TouchEvent) {
  if (!isTelegramMiniApp()) return;
  const scale = (event as TouchEvent & { scale?: number }).scale;
  if (typeof scale === "number" && scale !== 1) event.preventDefault();
}

function preventCtrlWheelZoom(event: WheelEvent) {
  if (!isTelegramMiniApp()) return;
  if (event.ctrlKey) event.preventDefault();
}

function preventKeyboardZoom(event: KeyboardEvent) {
  if (!isTelegramMiniApp()) return;
  if (!(event.ctrlKey || event.metaKey)) return;
  if (event.key === "+" || event.key === "=" || event.key === "-" || event.key === "_" || event.key === "0") {
    event.preventDefault();
  }
}

/** Synchronizes Telegram chrome + disables zoom / resize in the WebView. */
export function TelegramThemeProvider() {
  useEffect(() => {
    let timer: number | undefined;

    const applyTheme = () => {
      const webApp = window.Telegram?.WebApp;
      if (!webApp || !isTelegramMiniApp(webApp)) return false;

      document.documentElement.classList.add("tg-webapp");
      document.documentElement.style.colorScheme = "dark";

      try {
        webApp.setHeaderColor?.(TELEGRAM_COLORS.header);
        webApp.setBackgroundColor?.(TELEGRAM_COLORS.background);
        webApp.setBottomBarColor?.(TELEGRAM_COLORS.bottomBar);
        configureTelegramCompactViewport(webApp);
      } catch {
        // Older Telegram clients may expose only part of the WebApp API.
      }
      return true;
    };

    if (!applyTheme()) {
      timer = window.setTimeout(applyTheme, 250);
    }

    // Compact mode follows Telegram's own viewport; only keep safe-area values synced.
    const handleViewportChanged = () => {
      const webApp = window.Telegram?.WebApp;
      if (!webApp) return;
      syncTelegramSafeArea(webApp);
    };
    const handleSafeAreaChanged = () => {
      syncTelegramSafeArea(window.Telegram?.WebApp);
    };
    const handleThemeChanged = () => {
      applyTheme();
    };

    window.Telegram?.WebApp.onEvent?.("themeChanged", handleThemeChanged);
    window.Telegram?.WebApp.onEvent?.("viewportChanged", handleViewportChanged);
    window.Telegram?.WebApp.onEvent?.("fullscreenChanged", handleViewportChanged);
    window.Telegram?.WebApp.onEvent?.("fullscreenFailed", handleViewportChanged);
    window.Telegram?.WebApp.onEvent?.("safeAreaChanged", handleSafeAreaChanged);
    window.Telegram?.WebApp.onEvent?.("contentSafeAreaChanged", handleSafeAreaChanged);

    document.addEventListener("gesturestart", preventZoomGesture, { passive: false });
    document.addEventListener("gesturechange", preventZoomGesture, { passive: false });
    document.addEventListener("gestureend", preventZoomGesture, { passive: false });
    document.addEventListener("touchmove", preventMultiTouchZoom, { passive: false });
    document.addEventListener("touchmove", preventGestureZoom, { passive: false });
    document.addEventListener("wheel", preventCtrlWheelZoom, { passive: false });
    document.addEventListener("keydown", preventKeyboardZoom);

    const vv = window.visualViewport;
    const pinViewportScale = () => {
      if (!isTelegramMiniApp() || !vv || vv.scale === 1) return;
      window.scrollTo({ top: 0, left: 0, behavior: "instant" as ScrollBehavior });
    };
    vv?.addEventListener("resize", pinViewportScale);
    vv?.addEventListener("scroll", pinViewportScale);

    return () => {
      if (timer) window.clearTimeout(timer);
      window.Telegram?.WebApp.offEvent?.("themeChanged", handleThemeChanged);
      window.Telegram?.WebApp.offEvent?.("viewportChanged", handleViewportChanged);
      window.Telegram?.WebApp.offEvent?.("fullscreenChanged", handleViewportChanged);
      window.Telegram?.WebApp.offEvent?.("fullscreenFailed", handleViewportChanged);
      window.Telegram?.WebApp.offEvent?.("safeAreaChanged", handleSafeAreaChanged);
      window.Telegram?.WebApp.offEvent?.("contentSafeAreaChanged", handleSafeAreaChanged);
      document.removeEventListener("gesturestart", preventZoomGesture);
      document.removeEventListener("gesturechange", preventZoomGesture);
      document.removeEventListener("gestureend", preventZoomGesture);
      document.removeEventListener("touchmove", preventMultiTouchZoom);
      document.removeEventListener("touchmove", preventGestureZoom);
      document.removeEventListener("wheel", preventCtrlWheelZoom);
      document.removeEventListener("keydown", preventKeyboardZoom);
      vv?.removeEventListener("resize", pinViewportScale);
      vv?.removeEventListener("scroll", pinViewportScale);
    };
  }, []);

  return null;
}
