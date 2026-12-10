"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { isDesignMode } from "@/lib/design-mode";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import {
  getPageOnboardingReady,
  subscribePageOnboardingReady,
} from "@/lib/onboarding/page-ready";
import { showToast } from "@/lib/toast-store";

type PrizeWeekWinResponse = {
  pending: boolean;
  week_key?: string;
  prize?: string;
};

const TOAST_DURATION_MS = 2400;
const POST_READY_DELAY_MS = 350;

export function PrizeWeekWinToast() {
  const { user, locale } = useAuth();
  const pathname = stripLocale(usePathname() || "/");
  const pageReady = useSyncExternalStore(
    subscribePageOnboardingReady,
    getPageOnboardingReady,
    () => null,
  );
  const firedRef = useRef(false);
  const timerRef = useRef<number | null>(null);

  const shopReady =
    pageReady?.page === "/shop" && pageReady.ready === true && pathname === "/shop";

  useEffect(() => {
    if (!user?.id || isDesignMode() || firedRef.current || pathname !== "/shop") {
      return undefined;
    }
    if (!shopReady) return undefined;

    timerRef.current = window.setTimeout(() => {
      void (async () => {
        if (firedRef.current) return;
        try {
          const res = await apiFetch<PrizeWeekWinResponse>("/me/prize-week-win");
          if (!res.pending || !res.week_key || !res.prize?.trim()) return;
          firedRef.current = true;
          const t = dictionaries[locale];
          const message = t.prizeWeekWinToast.replace("{prize}", res.prize.trim());
          showToast(message, "success", TOAST_DURATION_MS, `prize-win:${res.week_key}`);
          void apiFetch("/me/prize-week-win/ack", {
            method: "POST",
            body: JSON.stringify({ week_key: res.week_key }),
          }).catch(() => undefined);
        } catch {
          /* keep shop calm — no error toast */
        }
      })();
    }, POST_READY_DELAY_MS);

    return () => {
      if (timerRef.current != null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [locale, pathname, shopReady, user?.id]);

  return null;
}