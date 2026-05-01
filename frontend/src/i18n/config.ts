import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import LanguageDetector from 'i18next-browser-languagedetector';
import en from './locales/en.json';
import ru from './locales/ru.json';
import uz from './locales/uz.json';

const resources = {
  en: { translation: en },
  ru: { translation: ru },
  uz: { translation: uz },
};

const SUPPORTED_LANGUAGES = new Set(['en', 'ru', 'uz']);

/**
 * Detect the initial language with the following priority:
 *  1. Telegram WebApp user language_code (most authoritative)
 *  2. Previously saved choice in localStorage
 *  3. Browser navigator language
 *  4. Fallback → 'en'
 */
function detectInitialLanguage(): string {
  // 1. Telegram language_code
  try {
    const tg = (window as any).Telegram?.WebApp;
    if (tg?.initDataUnsafe?.user?.language_code) {
      const tgLang = tg.initDataUnsafe.user.language_code.split('-')[0].toLowerCase();
      if (SUPPORTED_LANGUAGES.has(tgLang)) {
        localStorage.setItem('i18nextLng', tgLang);
        return tgLang;
      }
    }
  } catch { /* ignore */ }

  // 2. localStorage
  try {
    const saved = localStorage.getItem('i18nextLng');
    if (saved && SUPPORTED_LANGUAGES.has(saved)) return saved;
  } catch { /* ignore */ }

  // 3. Browser navigator
  try {
    const nav = navigator.language?.split('-')[0].toLowerCase();
    if (nav && SUPPORTED_LANGUAGES.has(nav)) return nav;
  } catch { /* ignore */ }

  // 4. Default
  return 'en';
}

i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources,
    lng: detectInitialLanguage(),
    fallbackLng: 'en',
    interpolation: {
      escapeValue: false,
    },
    detection: {
      order: ['localStorage', 'navigator'],
      caches: ['localStorage'],
    },
  });

export default i18n;

