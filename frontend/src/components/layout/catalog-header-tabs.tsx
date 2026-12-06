"use client";

import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { warmRouteData } from "@/lib/warm-app-data";

/** List routes that show NFT | Gifts center pill in the main header. */
export function isCatalogListPath(pathname: string): boolean {
  const path = stripLocale(pathname);
  return path === "/gifts" || path === "/nfts";
}

/**
 * Premium-service MainHeader product switcher:
 * center pill with two links (NFT | Gifts).
 */
export function CatalogHeaderPill({ className }: { className?: string }) {
  const pathname = stripLocale(usePathname() || "/");
  const { locale, user, publicConfig } = useAuth();
  const t = dictionaries[locale];
  const nftEnabled = Boolean(publicConfig?.nft_inventory_enabled);

  if (!isCatalogListPath(pathname)) return null;
  // Without NFT marketplace, gifts list is a normal titled page (no switcher).
  if (!nftEnabled) return null;

  const tabs = [
    { id: "gifts", href: "/gifts", label: t.navGifts },
    { id: "nfts", href: "/nfts", label: t.navNfts },
  ] as const;
  const activeId = pathname === "/nfts" ? "nfts" : "gifts";

  return (
    <div
      className={cn(
        "relative inline-grid grid-cols-2 items-center rounded-full bg-surface p-[1.5px]",
        className,
      )}
      role="tablist"
      aria-label={t.catalogTabsAria}
      data-onboard="catalog-tabs"
    >
      {!activeId ? (
        <span
          className="pointer-events-none absolute left-1/2 top-1/2 z-10 h-3 w-px -translate-x-1/2 -translate-y-1/2 bg-border"
          aria-hidden
        />
      ) : null}
      {tabs.map((tab) => {
        const active = tab.id === activeId;
        return (
          <LocalizedLink
            key={tab.id}
            href={tab.href}
            prefetch
            role="tab"
            aria-selected={active}
            onPointerEnter={() => warmRouteData(tab.href, { locale, userId: user?.id })}
            onFocus={() => warmRouteData(tab.href, { locale, userId: user?.id })}
            className={cn(
              "flex w-full items-center justify-center rounded-full px-3 py-2",
              "text-xs font-semibold transition",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              active
                ? "bg-surface-elevated text-foreground"
                : "bg-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {tab.label}
          </LocalizedLink>
        );
      })}
    </div>
  );
}
