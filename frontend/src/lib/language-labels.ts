import { dictionaries, type Locale } from "@/lib/i18n";
import { getLanguageLabel, type AppLanguageId } from "@/lib/i18n/locale";

const LANGUAGE_NAME_KEYS = {
  en: "languageNameEn",
  ru: "languageNameRu",
  uz: "languageNameUz",
} as const satisfies Record<AppLanguageId, keyof typeof dictionaries.en>;

/** Native endonym plus the name in the user's preferred UI locale, e.g. `English (Английский)`. */
export function getLanguageSettingsTrailing(
  languageId: AppLanguageId,
  preferredLocale: Locale,
): string {
  const native = getLanguageLabel(languageId);
  const translated = dictionaries[preferredLocale][LANGUAGE_NAME_KEYS[languageId]];
  return `${native} (${translated})`;
}

/** Full label for language pickers: native endonym + preferred-locale translation. */
export function getLanguagePickerLabel(
  languageId: AppLanguageId,
  preferredLocale: Locale,
): string {
  return getLanguageSettingsTrailing(languageId, preferredLocale);
}
