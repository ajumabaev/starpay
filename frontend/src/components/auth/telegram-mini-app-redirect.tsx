"use client";

import { useLayoutEffect, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";

import { useLocalizedRouter } from "@/components/ui/localized-link";
import { isMarketingHomePath, isOfferPublicPath } from "@/lib/public-web-paths";
import { skipsMarketingLanding } from "@/lib/pwa-display";

function landingBlocked(pathname: string): boolean {
  return skipsMarketingLanding() && (isMarketingHomePath(pathname) || isOfferPublicPath(pathname));
}

/** Mini App must not see the marketing site — send every landing URL to /shop. */
export function TelegramMiniAppRedirect({ children }: { children?: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useLocalizedRouter();
  // Lazy initializer: the very first client render already blocks the landing instead of
  // waiting for useLayoutEffect, so there is no client-side flash after hydration.
  const [hold, setHold] = useState(() => landingBlocked(pathname));

  useLayoutEffect(() => {
    if (!landingBlocked(pathname)) {
      setHold(false);
      return;
    }
    setHold(true);
    router.replace("/shop");
  }, [pathname, router]);

  // Never re-trigger SplashScreen after initial boot — hold a blank background while /shop replaces.
  if (hold) return <div className="min-h-dvh bg-background" aria-hidden />;
  return children ?? null;
}
