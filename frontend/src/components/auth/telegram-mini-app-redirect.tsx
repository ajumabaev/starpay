"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";

import { useLocalizedRouter } from "@/components/ui/localized-link";
import { isMarketingHomePath } from "@/lib/public-web-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

/** Mini App entry should land on /shop, not marketing /. */
export function TelegramMiniAppRedirect() {
  const pathname = usePathname() || "/";
  const router = useLocalizedRouter();

  useEffect(() => {
    if (!isTelegramMiniApp()) return;
    if (!isMarketingHomePath(pathname)) return;
    router.replace("/shop");
  }, [pathname, router]);

  return null;
}