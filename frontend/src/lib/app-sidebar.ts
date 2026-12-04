/** Desktop app sidebar — same behavior tier as ds-store dashboard rail. */

export const APP_SIDEBAR_ICON_WIDTH = 56;
export const APP_SIDEBAR_DEFAULT_WIDTH = 240;
export const APP_SIDEBAR_MAX_WIDTH = 280;
export const APP_SIDEBAR_ICON_MODE_MAX = 120;

export const APP_SIDEBAR_WIDTH_STORAGE_KEY = "starpay-app-sidebar-width";
export const APP_SIDEBAR_OPEN_STORAGE_KEY = "starpay-app-sidebar-open";

export const APP_DESKTOP_MQ = "(min-width: 1024px)";

export function clampAppSidebarWidth(width: number): number {
  return Math.min(APP_SIDEBAR_MAX_WIDTH, Math.max(APP_SIDEBAR_ICON_WIDTH, Math.round(width)));
}

export function isAppDesktopViewport(): boolean {
  if (typeof window === "undefined") return false;
  return window.matchMedia(APP_DESKTOP_MQ).matches;
}

export function isAppSidebarIconMode(width: number): boolean {
  return width <= APP_SIDEBAR_ICON_MODE_MAX;
}

export function readStoredAppSidebarOpen(): boolean {
  if (typeof window === "undefined") return true;
  try {
    const raw = window.localStorage.getItem(APP_SIDEBAR_OPEN_STORAGE_KEY);
    if (raw == null) return true;
    return raw === "1" || raw === "true";
  } catch {
    return true;
  }
}

export function persistAppSidebarOpen(open: boolean): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(APP_SIDEBAR_OPEN_STORAGE_KEY, open ? "1" : "0");
  } catch {
    /* ignore */
  }
}

export function readStoredAppSidebarWidth(): number {
  if (typeof window === "undefined") return APP_SIDEBAR_DEFAULT_WIDTH;
  try {
    const raw = window.localStorage.getItem(APP_SIDEBAR_WIDTH_STORAGE_KEY);
    if (!raw) return APP_SIDEBAR_DEFAULT_WIDTH;
    const value = Number(raw);
    if (!Number.isFinite(value)) return APP_SIDEBAR_DEFAULT_WIDTH;
    return clampAppSidebarWidth(value);
  } catch {
    return APP_SIDEBAR_DEFAULT_WIDTH;
  }
}

/**
 * Width to expand to. Never an icon-rail width: a rail dragged down by hand is stored as the
 * last width, and expanding "to" it would leave the toggle button looking dead.
 */
export function readStoredAppSidebarExpandedWidth(): number {
  const stored = readStoredAppSidebarWidth();
  return isAppSidebarIconMode(stored) ? APP_SIDEBAR_DEFAULT_WIDTH : stored;
}

export function persistAppSidebarWidth(width: number): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(APP_SIDEBAR_WIDTH_STORAGE_KEY, String(clampAppSidebarWidth(width)));
  } catch {
    /* ignore */
  }
}

export function markAppSidebarReady(): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.starpaySidebarReady = "1";
}