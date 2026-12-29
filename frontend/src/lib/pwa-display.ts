import { isTelegramMiniApp } from "@/lib/telegram-webapp";

/** Installed home-screen / desktop PWA, including iOS Safari standalone. */
export function isInstalledPwa(): boolean {
  if (typeof window === "undefined") return false;
  try {
    if (window.matchMedia("(display-mode: standalone)").matches) return true;
  } catch {
    /* matchMedia may be missing */
  }
  return Boolean((window.navigator as Navigator & { standalone?: boolean }).standalone);
}

/** Mini App and installed PWA skip the marketing landing and open /shop. */
export function skipsMarketingLanding(): boolean {
  return isTelegramMiniApp() || isInstalledPwa();
}
