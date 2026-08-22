"use client";

import { Spinner } from "@/components/ui/spinner";
import { dictionaries, type Locale } from "@/lib/i18n";

/**
 * Full-screen boot UI only — Telegram init, public config, auth/session.
 * Never use for in-app data fetches (those use skeleton loaders on pages).
 */
export function SplashScreen({ locale = "ru" }: { locale?: Locale }) {
  const label = dictionaries[locale]?.splashText || dictionaries.ru.splashText;
  return (
    <main className="fixed inset-0 z-[60] flex min-h-dvh flex-col items-center justify-center gap-5 bg-background p-6 text-center">
      <Spinner className="text-primary" label={label} />
      <p className="mt-2 text-sm text-muted-foreground">{label}</p>
    </main>
  );
}
