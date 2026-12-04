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
  readPersistedLocale,
  readStoredLocale,
  resolveBootLocale,
  writeStoredLocale,
} from "@/lib/locale-preference";
import { getLocaleFromPathname, swapLocale } from "@/lib/i18n/locale";

type LocaleContextValue = {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  ready: boolean;
};

const LocaleContext = createContext<LocaleContextValue | null>(null);

function localeFromPath(pathname: string | null | undefined): Locale | null {
  return getLocaleFromPathname(pathname || "");
}

/**
 * Initial state must equal the server render (URL locale) so SSR'd landing/legal markup
 * hydrates cleanly. The layout effect below swaps to the persisted / Telegram locale before paint.
 */
function resolveInitialLocale(pathname: string | null | undefined): Locale {
  return localeFromPath(pathname) ?? resolveBootLocale(pathname ?? undefined);
}

export function LocaleProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [locale, setLocaleState] = useState<Locale>(() => resolveInitialLocale(pathname));
  const [ready, setReady] = useState(() => Boolean(localeFromPath(pathname)));
  const intendedLocaleRef = useRef<Locale | null>(null);

  const applyLocale = useCallback((next: Locale, persist: boolean) => {
    applyClientLocale(next);
    setLocaleState(next);
    if (persist) {
      writeStoredLocale(next);
    }
  }, []);

  useLayoutEffect(() => {
    const fromUrl = localeFromPath(pathname);
    const stored = readStoredLocale();
    const persisted = readPersistedLocale();
    const boot = resolveBootLocale(pathname);

    // Persisted preference (localStorage/cookie) wins — sync URL without flashing URL locale.
    if (persisted && fromUrl && persisted !== fromUrl) {
      if (!intendedLocaleRef.current || intendedLocaleRef.current === persisted) {
        intendedLocaleRef.current = persisted;
        applyLocale(persisted, true);
        const nextPath = swapLocale(pathname, persisted);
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
      const shouldPersist = Boolean(stored && stored === boot);
      applyLocale(boot, shouldPersist);
      if (boot !== fromUrl) {
        router.replace(swapLocale(pathname, boot));
      }
      setReady(true);
      return;
    }

    applyLocale(boot, Boolean(stored));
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
