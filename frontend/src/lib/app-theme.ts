import { isTelegramMiniApp } from "@/lib/telegram-webapp";

export const THEME_STORAGE_KEY = "starpay-theme-mode";

export type AppThemeMode = "system" | "light" | "dark";
export type EffectiveTheme = "light" | "dark";

export const APP_THEME_MODES: AppThemeMode[] = ["system", "light", "dark"];

export function isKnownThemeMode(value: string | null | undefined): value is AppThemeMode {
  return value === "system" || value === "light" || value === "dark";
}

export function readStoredThemeMode(): AppThemeMode {
  if (typeof window === "undefined") return "system";
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (isKnownThemeMode(stored)) return stored;
  } catch {
    // ignore
  }
  return "system";
}

export function writeStoredThemeMode(mode: AppThemeMode): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // ignore
  }
}

export function systemPrefersDark(): boolean {
  if (typeof window === "undefined") return true;
  try {
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  } catch {
    return true;
  }
}

export function resolveEffectiveTheme(mode: AppThemeMode): EffectiveTheme {
  if (mode === "light") return "light";
  if (mode === "dark") return "dark";
  if (typeof window !== "undefined") {
    const webApp = window.Telegram?.WebApp;
    if (webApp && isTelegramMiniApp(webApp)) {
      const scheme = webApp.colorScheme;
      if (scheme === "light" || scheme === "dark") return scheme;
    }
  }
  return systemPrefersDark() ? "dark" : "light";
}

export function applyDocumentTheme(mode: AppThemeMode): EffectiveTheme {
  if (typeof document === "undefined") return "dark";
  const effective = resolveEffectiveTheme(mode);
  const root = document.documentElement;
  root.classList.remove("light", "dark");
  root.classList.add(effective);
  root.style.colorScheme = effective;
  return effective;
}