"use client";

import { usePathname } from "next/navigation";
import { useLayoutEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { stripLocale } from "@/lib/i18n/locale";

/** Desktop browser: /profile hub has no page — use header account layer instead. */
export function ProfileDesktopHubRedirect() {
  const pathname = stripLocale(usePathname() || "/");
  const router = useLocalizedRouter();
  const desktopBrowser = useBrowserDesktopShell();

  useLayoutEffect(() => {
    if (!desktopBrowser) return;
    if (pathname !== "/profile") return;
    router.replace("/shop");
  }, [desktopBrowser, pathname, router]);

  return null;
}