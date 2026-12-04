"use client";

import { usePathname } from "next/navigation";

import { useBottomCtaBarModel, useBottomCtaHidden } from "@/components/layout/bottom-cta-bar";
import { cn } from "@/lib/cn";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { stripLocale } from "@/lib/i18n/locale";

export function DesktopMainBottomCta() {
  const desktop = useBrowserDesktopShell();
  const hidden = useBottomCtaHidden();
  const bar = useBottomCtaBarModel();
  const pathname = stripLocale(usePathname() || "/");

  if (!desktop || hidden || !bar) return null;

  const narrowBuyForm =
    pathname === "/stars" ||
    pathname === "/premium" ||
    pathname === "/referral" ||
    pathname === "/balance/topup" ||
    pathname === "/rewards/withdraw";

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