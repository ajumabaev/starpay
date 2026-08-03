"use client";

import { ReactNode, useCallback, useEffect, useState } from "react";

import { StatusPage } from "@/components/status-page";
import { useClientLocale } from "@/lib/use-client-locale";

export function NetworkGuard({ children }: { children: ReactNode }) {
  const { locale, ready } = useClientLocale();
  const resolvedLocale = ready ? locale : "en";
  const [offline, setOffline] = useState(false);

  const refresh = useCallback(() => {
    setOffline(typeof navigator !== "undefined" && !navigator.onLine);
  }, []);

  useEffect(() => {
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

  if (offline) {
    return (
      <StatusPage
        kind="offline"
        locale={resolvedLocale}
        onRetry={() => {
          refresh();
          if (navigator.onLine) window.location.reload();
        }}
      />
    );
  }

  return <>{children}</>;
}
