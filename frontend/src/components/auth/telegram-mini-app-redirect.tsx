"use client";

import { useLayoutEffect, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";

import { SplashScreen } from "@/components/splash-screen";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { isMarketingHomePath } from "@/lib/public-web-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

function landingBlocked(pathname: string): boolean {
  return isTelegramMiniApp() && isMarketingHomePath(pathname);
}

/** Mini App must not see the marketing site — send every landing URL to /shop. */
export function TelegramMiniAppRedirect({ children }: { children?: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useLocalizedRouter();
  const [hold, setHold] = useState(false);

  useLayoutEffect(() => {
    if (!landingBlocked(pathname)) {
      setHold(false);
      return;
    }
    setHold(true);
    router.replace("/shop");
  }, [pathname, router]);

  // Same screen as the boot splash — the hand-off stays seamless while /shop loads.
  if (hold) return <SplashScreen />;
  return children ?? null;
}
