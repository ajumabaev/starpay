"use client";

import { usePathname } from "next/navigation";
import { useLayoutEffect, useState } from "react";

import { Spinner } from "@/components/ui/spinner";
import { dictionaries } from "@/lib/i18n";
import { resolveBootLocale } from "@/lib/locale-preference";
import { OVERLAY_Z } from "@/lib/overlay-z-index";

/**
 * Full-screen boot UI only — Telegram init, public config, auth/session.
 * Label is applied in useLayoutEffect so SSR/hydration markup stays identical
 * (locale boot script + client preference would otherwise mismatch server text).
 */
export function SplashScreen() {
  const pathname = usePathname();
  const [label, setLabel] = useState<string | null>(null);

  useLayoutEffect(() => {
    const locale = resolveBootLocale(pathname);
    setLabel(dictionaries[locale]?.splashText ?? dictionaries.en.splashText);
  }, [pathname]);

  const spinnerLabel = label ?? "Loading";

  return (
    <main
      className="fixed inset-0 flex min-h-dvh flex-col items-center justify-center gap-5 bg-background p-6 text-center"
      style={{ zIndex: OVERLAY_Z.splash }}
    >
      <Spinner className="text-primary" label={spinnerLabel} />
      {label ? (
        <p className="mt-2 text-sm text-muted-foreground">{label}</p>
      ) : (
        <p className="mt-2 min-h-5 text-sm text-muted-foreground opacity-0" aria-hidden>
          {"\u00a0"}
        </p>
      )}
    </main>
  );
}
