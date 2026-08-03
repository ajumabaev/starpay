"use client";

import { Spinner } from "@/components/ui/spinner";

/**
 * Full-screen boot UI only — Telegram init, public config, auth/session.
 * Never use for in-app data fetches (those use skeleton loaders on pages).
 */
export function SplashScreen({ progressLabel }: { progressLabel?: string | null }) {
  return (
    <main className="fixed inset-0 z-[60] flex min-h-dvh flex-col items-center justify-center gap-5 bg-background p-6 text-center">
      <Spinner className="text-primary" label={progressLabel || "Loading"} />
      {progressLabel ? (
        <p className="mt-2 text-sm text-muted-foreground">{progressLabel}</p>
      ) : null}
    </main>
  );
}
