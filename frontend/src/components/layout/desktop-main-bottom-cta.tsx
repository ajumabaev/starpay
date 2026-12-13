"use client";

import { usePathname } from "next/navigation";

import {
  useBottomCtaBarModel,
  useBottomCtaOverlayHidden,
} from "@/components/layout/bottom-cta-bar";
import { useDesktopInlineCtaActive } from "@/components/layout/desktop-inline-cta";
import { cn } from "@/lib/cn";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { stripLocale } from "@/lib/i18n/locale";

export function DesktopMainBottomCta() {
  const desktop = useBrowserDesktopShell();
  const hidden = useBottomCtaOverlayHidden();
  const bar = useBottomCtaBarModel();
  const inlineActive = useDesktopInlineCtaActive();
  const pathname = stripLocale(usePathname() || "/");

  if (!desktop || hidden || !bar || inlineActive) return null;

  const narrowBuyForm =
    pathname === "/stars" ||
    pathname === "/premium" ||
    pathname === "/referral" ||
    pathname === "/subscriptions" ||
    pathname === "/balance/topup" ||
    pathname === "/profile/promocode" ||
    pathname === "/rewards/withdraw" ||
    /^\/inventory\/premium\/(3|6|12)$/.test(pathname) ||
    (pathname.startsWith("/orders/") && pathname.endsWith("/success"));

  return (
    <section
      className={cn(
        "mt-auto hidden w-full shrink-0 lg:block",
        "mx-auto px-[var(--space-page-x)] pb-[var(--space-page-y)] pt-4",
        narrowBuyForm ? "max-w-[600px]" : "max-w-[var(--content-max-width)]",
      )}
      aria-label={bar.label}
    >
      {bar.content}
    </section>
  );
}