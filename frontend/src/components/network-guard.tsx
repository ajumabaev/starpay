"use client";

import { ReactNode, useCallback, useEffect, useState } from "react";

import { StatusPage } from "@/components/status-page";
import { clearChunkReload } from "@/lib/chunk-reload";
import { useClientLocale } from "@/lib/use-client-locale";

export function NetworkGuard({ children }: { children: ReactNode }) {
  const { locale } = useClientLocale();
  const [offline, setOffline] = useState(false);

  const refresh = useCallback(() => {
    setOffline(typeof navigator !== "undefined" && !navigator.onLine);
  }, []);

  useEffect(() => {
    clearChunkReload();
    refresh();
    const onOnline = () => setOffline(false);
    const onOffline = () => setOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [refresh]);

  return (
    <>
      {children}
      {offline ? (
        <div className="fixed inset-0 z-50 bg-background">
          <StatusPage
            kind="offline"
            locale={locale}
            onRetry={() => {
              refresh();
              if (navigator.onLine) window.location.reload();
            }}
          />
        </div>
      ) : null}
    </>
  );
}
