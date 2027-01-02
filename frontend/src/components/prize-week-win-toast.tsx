"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { StarIcon } from "@/components/icons/star-icon";
import { apiFetch } from "@/lib/api";
import { isDesignMode } from "@/lib/design-mode";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import {
  getPageOnboardingReady,
  subscribePageOnboardingReady,
} from "@/lib/onboarding/page-ready";
import { formatInteger } from "@/lib/numbers";
import { showToast } from "@/lib/toast-store";

type PrizeWeekWinResponse = {
  pending: boolean;
  week_key?: string;
  prize_kind?: string;
  stars_amount?: number;
};

const TOAST_DURATION_MS = 2400;
const POST_READY_DELAY_MS = 350;

function normalizePrizeKind(kind: string | undefined): string {
  return (kind || "").trim().toLowerCase();
}

function usesInventoryCopy(kind: string): boolean {
  return kind === "gift" || kind === "nft" || kind === "premium";
}

export function PrizeWeekWinToast() {
  const { user, locale, refreshMe } = useAuth();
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
          if (!res.pending || !res.week_key) return;

          const kind = normalizePrizeKind(res.prize_kind);
          const t = dictionaries[locale];
          firedRef.current = true;

          if (usesInventoryCopy(kind)) {
            const message = t.prizeWeekWinToastInventory;
            showToast(message, "success", TOAST_DURATION_MS, `prize-win:${res.week_key}`);
          } else if (kind === "stars") {
            const amount = Number(res.stars_amount);
            if (!Number.isFinite(amount) || amount <= 0) {
              firedRef.current = false;
              return;
            }
            const amountLabel = formatInteger(amount);
            const a11y = `${t.prizeWeekWinToastStarsPrefix} ${amountLabel} ${t.prizeWeekWinToastStarsSuffix}`;
            const content = (
              <span className="inline-flex flex-wrap items-center gap-x-1 gap-y-0.5">
                <span>{t.prizeWeekWinToastStarsPrefix}</span>
                <span className="inline-flex items-center gap-0.5 font-semibold tabular-nums text-price">
                  {amountLabel}
                  <StarIcon className="h-3.5 w-3.5 shrink-0" color="currentColor" />
                </span>
                <span>{t.prizeWeekWinToastStarsSuffix}</span>
              </span>
            );
            showToast(
              a11y,
              "success",
              TOAST_DURATION_MS,
              `prize-win:${res.week_key}`,
              false,
              content,
            );
          } else {
            firedRef.current = false;
            return;
          }

          void apiFetch("/me/prize-week-win/ack", {
            method: "POST",
            body: JSON.stringify({ week_key: res.week_key }),
          }).catch(() => undefined);
          if (usesInventoryCopy(kind)) void refreshMe().catch(() => undefined);
        } catch {
          firedRef.current = false;
        }
      })();
    }, POST_READY_DELAY_MS);

    return () => {
      if (timerRef.current != null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [locale, pathname, refreshMe, shopReady, user?.id]);

  return null;
}