import { dictionaries, type Locale } from "@/lib/i18n";
import type { AppThemeMode } from "@/lib/app-theme";

export function getThemeLabel(mode: AppThemeMode, locale: Locale): string {
  const t = dictionaries[locale];
  if (mode === "light") return t.themeLight;
  if (mode === "dark") return t.themeDark;
  return t.themeSystem;
}