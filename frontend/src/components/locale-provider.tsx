"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  ReactNode,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import type { Locale } from "@/lib/i18n";
import { isKnownLanguage } from "@/lib/i18n/locale";
import {
  applyClientLocale,
  detectClientLocale,
  readStoredLocale,
  writeStoredLocale,
} from "@/lib/locale-preference";
import { getLocaleFromPathname, swapLocale } from "@/lib/i18n/locale";

type LocaleContextValue = {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  ready: boolean;
};

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [locale, setLocaleState] = useState<Locale>("en");
  const [ready, setReady] = useState(false);
  const intendedLocaleRef = useRef<Locale | null>(null);

  const applyLocale = useCallback((next: Locale, persist: boolean) => {
    applyClientLocale(next);
    setLocaleState(next);
    if (persist) {
      writeStoredLocale(next);
    }
  }, []);

  useLayoutEffect(() => {
    const fromUrl = getLocaleFromPathname(pathname);
    const stored = readStoredLocale();

    // Prefer last persisted preference (usually DB-synced) over Accept-Language URL.
    if (stored && fromUrl && stored !== fromUrl) {
      if (!intendedLocaleRef.current || intendedLocaleRef.current === stored) {
        intendedLocaleRef.current = stored;
        applyLocale(stored, false);
        const nextPath = swapLocale(pathname, stored);
        if (nextPath !== pathname) {
          router.replace(nextPath);
        } else {
          intendedLocaleRef.current = null;
        }
        setReady(true);
        return;
      }
    }

    if (fromUrl) {
      if (intendedLocaleRef.current && fromUrl !== intendedLocaleRef.current) {
        return;
      }
      intendedLocaleRef.current = null;
      // Do not persist URL alone — device Accept-Language must not overwrite DB locale cookie.
      applyLocale(fromUrl, false);
      setReady(true);
      return;
    }

    const next = stored ?? detectClientLocale();
    applyLocale(next, Boolean(stored));
    setReady(true);
  }, [applyLocale, pathname, router]);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback(
    (next: Locale) => {
      if (!isKnownLanguage(next)) return;
      intendedLocaleRef.current = next;
      applyLocale(next, true);
      const nextPath = swapLocale(pathname, next);
      if (nextPath !== pathname) {
        router.replace(nextPath);
      } else {
        intendedLocaleRef.current = null;
      }
    },
    [applyLocale, pathname, router],
  );

  const value = useMemo(() => ({ locale, setLocale, ready }), [locale, setLocale, ready]);

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}

export function useLocaleContext() {
  const ctx = useContext(LocaleContext);
  if (!ctx) throw new Error("useLocaleContext must be used within LocaleProvider");
  return ctx;
}
