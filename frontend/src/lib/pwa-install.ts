import { apiFetch } from "@/lib/api";
import { stripLocale } from "@/lib/i18n/locale";
import { isInstalledPwa } from "@/lib/pwa-display";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

const SOURCE_KEY = "starpay-pwa-install-source";
const PENDING_KEY = "starpay-pwa-install-pending";
const SOURCE_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;

export type BeforeInstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
};

type InstallWindow = Window & {
  __starpayInstallPrompt?: BeforeInstallPromptEvent;
  __starpayInstallPromptCalled?: number;
};

export type ClientChannel = "mini_app" | "pwa" | "browser";

let deferredPrompt: BeforeInstallPromptEvent | null = null;
let captureStarted = false;

export function normalizeInstallSource(raw: string | null | undefined): string {
  const value = (raw || "").trim().toLowerCase().slice(0, 64);
  return SOURCE_RE.test(value) ? value : "";
}

export function detectInstallPlatform(): string {
  if (typeof navigator === "undefined") return "web";
  const ua = navigator.userAgent || "";
  if (/iPhone|iPad|iPod/i.test(ua)) return "ios";
  if (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1) return "ios";
  if (/Android/i.test(ua)) return "android";
  if (/Windows/i.test(ua)) return "windows";
  if (/Mac OS X|Macintosh/i.test(ua)) return "macos";
  if (/Linux/i.test(ua)) return "linux";
  return "web";
}

export function detectClientChannel(): ClientChannel {
  if (isTelegramMiniApp()) return "mini_app";
  if (isInstalledPwa()) return "pwa";
  return "browser";
}

/** Source from `/install?={value}`. Empty query is a plain install with no source. */
export function installSourceFromSearch(search: string): string {
  const raw = (search.startsWith("?") ? search.slice(1) : search).trim();
  if (!raw.startsWith("=")) return "";
  try {
    return normalizeInstallSource(decodeURIComponent(raw.slice(1).split("&")[0] || ""));
  } catch {
    return "";
  }
}

/** First non-empty `/install?={value}` wins. Later links do not replace the stored source. */
export function rememberInstallSourceFromSearch(search: string): string {
  const existing = readInstallSource();
  if (existing) return existing;
  const source = installSourceFromSearch(search);
  if (!source) return existing;
  try {
    localStorage.setItem(SOURCE_KEY, source);
  } catch {
    /* private mode */
  }
  return source;
}

export function readInstallSource(): string {
  try {
    return normalizeInstallSource(localStorage.getItem(SOURCE_KEY));
  } catch {
    return "";
  }
}

export function markInstallPending(): void {
  try {
    localStorage.setItem(PENDING_KEY, "1");
  } catch {
    /* ignore */
  }
}

export function hasInstallPending(): boolean {
  try {
    return localStorage.getItem(PENDING_KEY) === "1";
  } catch {
    return false;
  }
}

export function clearInstallPending(): void {
  try {
    localStorage.removeItem(PENDING_KEY);
  } catch {
    /* ignore */
  }
}

function takeBootPrompt(): void {
  const pending = (window as InstallWindow).__starpayInstallPrompt;
  if (!pending) return;
  deferredPrompt = pending;
  delete (window as InstallWindow).__starpayInstallPrompt;
}

export function captureInstallPrompt(): void {
  if (typeof window === "undefined") return;
  takeBootPrompt();
  if (captureStarted) return;
  captureStarted = true;
  if ("serviceWorker" in navigator) {
    void navigator.serviceWorker.getRegistrations().then((regs) => {
      regs.forEach((reg) => {
        void reg.unregister();
      });
    }).catch(() => undefined);
  }
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event as BeforeInstallPromptEvent;
    window.dispatchEvent(new Event("starpay-install-ready"));
  });
  window.addEventListener("appinstalled", () => {
    deferredPrompt = null;
    markInstallPending();
  });
}

export function hasDeferredInstallPrompt(): boolean {
  takeBootPrompt();
  return deferredPrompt != null;
}

export type InstallPromptResult = "accepted" | "dismissed" | "unavailable" | "blocked";

let promptInFlight = false;

export async function triggerInstallPrompt(): Promise<InstallPromptResult> {
  takeBootPrompt();
  const event = deferredPrompt;
  if (!event) return "unavailable";
  if (promptInFlight) return "blocked";
  promptInFlight = true;
  try {
    await event.prompt();
  } catch {
    // Keep the event: Chrome rejects prompt() until a real tap.
    promptInFlight = false;
    return "blocked";
  }
  deferredPrompt = null;
  try {
    const choice = await event.userChoice;
    if (choice.outcome === "accepted") markInstallPending();
    return choice.outcome;
  } finally {
    promptInFlight = false;
  }
}

/** Click handler: prompt() is allowed because this runs inside a user gesture. */
export async function requestInstallFromGesture(): Promise<"prompted" | "unavailable"> {
  captureInstallPrompt();
  if (!hasDeferredInstallPrompt()) return "unavailable";
  const result = await triggerInstallPrompt();
  return result === "accepted" || result === "dismissed" ? "prompted" : "unavailable";
}

export function isInstallPathname(pathname: string): boolean {
  const path = stripLocale(pathname).replace(/\/$/, "") || "/";
  return path === "/install";
}

export async function reportPwaInstall(): Promise<void> {
  await apiFetch("/me/pwa-install", {
    method: "POST",
    body: JSON.stringify({
      source: readInstallSource(),
      platform: detectInstallPlatform(),
    }),
  });
  clearInstallPending();
}

export function shouldReportInstalledApp(): boolean {
  return isInstalledPwa() || hasInstallPending();
}

export async function reportClientChannel(): Promise<void> {
  await apiFetch("/me/client-channel", {
    method: "POST",
    body: JSON.stringify({ channel: detectClientChannel() }),
  });
}
