"use client";

import { useCallback, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { stopAnalytics } from "@/lib/analytics";
import { stopDomainEventStream } from "@/lib/domain-events";
import {
  bindCatalogCacheIdentity,
  clearCatalogQueryCache,
} from "@/lib/query-cache";

/**
 * Open-web sign-out: clear the cookies, then leave for the landing with a full page load so no
 * signed-in state survives and the shop auth gate never flashes on the way out.
 */
export function useBrowserSignOut(): { busy: boolean; signOut: () => Promise<void> } {
  const { locale, user } = useAuth();
  const [busy, setBusy] = useState(false);

  const signOut = useCallback(async () => {
    setBusy(true);
    try {
      await apiFetch("/auth/logout", { method: "POST", skipAuthRefresh: true });
    } catch (error) {
      // The page reloads below either way; a stale refresh cookie is rejected on the next restore.
      console.warn("[auth] logout request failed", error);
    }
    stopAnalytics();
    stopDomainEventStream();
    if (user?.id) clearCatalogQueryCache(user.id);
    bindCatalogCacheIdentity(null, null);
    window.location.assign(`/${locale}`);
  }, [locale, user?.id]);

  return { busy, signOut };
}
