"use client";

import { useEffect } from "react";

import { useAuth } from "@/components/auth-provider";
import {
  captureInstallPrompt,
  isInstallPathname,
  rememberInstallSourceFromSearch,
  reportClientChannel,
  reportPwaInstall,
  shouldReportInstalledApp,
} from "@/lib/pwa-install";

const CHANNEL_KEY = "starpay-client-channel-sent";

/** After login, record the first PWA install and the current access surface. */
export function PwaInstallReporter() {
  const { user, updateMe } = useAuth();

  useEffect(() => {
    captureInstallPrompt();
    if (isInstallPathname(window.location.pathname)) {
      rememberInstallSourceFromSearch(window.location.search);
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    if (shouldReportInstalledApp()) {
      void reportPwaInstall()
        .then(() => {
          if (!user.pwa_installed) updateMe({ ...user, pwa_installed: true });
        })
        .catch(() => undefined);
    }
    try {
      if (sessionStorage.getItem(CHANNEL_KEY) === "1") return;
      sessionStorage.setItem(CHANNEL_KEY, "1");
    } catch {
      return;
    }
    void reportClientChannel().catch(() => {
      try {
        sessionStorage.removeItem(CHANNEL_KEY);
      } catch {
        /* ignore */
      }
    });
  }, [user]);

  return null;
}
