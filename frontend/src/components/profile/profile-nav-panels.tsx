"use client";

import { usePathname } from "next/navigation";
import { CaretRight } from "@phosphor-icons/react";

import { LocalizedLink } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { ProfileMenuIcon } from "@/components/profile/profile-menu-icon";
import { cn } from "@/lib/cn";
import { useProfileMenuItems, type ProfileMenuItem } from "@/lib/hooks/use-profile-menu-items";
import { stripLocale } from "@/lib/i18n/locale";
import { openTelegramContactLink } from "@/lib/telegram-channel";

export function ProfileNavPanels() {
  const pathname = stripLocale(usePathname() || "/");
  const { groups, linkItems, subPending } = useProfileMenuItems();

  const allGroups = [...groups];
  if (linkItems.length > 0) {
    allGroups.push({ id: "links", items: linkItems });
  }

  return (
    <div className="flex flex-col gap-2" data-onboard="profile-menu">
      {allGroups.map((group) => {
        if (group.items.length === 0 && !(group.id === "account" && subPending)) return null;

        return (
          <div
            key={group.id}
            className="divide-y divide-border-subtle overflow-hidden rounded-[16px] bg-surface"
          >
            {group.id === "account" && subPending ? (
              <div className="flex h-[72px] items-center gap-3 px-4">
                <Skeleton className="h-11 w-11 shrink-0 rounded-full" />
                <Skeleton className="h-4 w-28" />
                <Skeleton className="ml-auto h-4 w-20" />
              </div>
            ) : null}
            {group.items.map((item) => (
              <ProfileNavRow key={item.id} item={item} pathname={pathname} />
            ))}
          </div>
        );
      })}
    </div>
  );
}

function profileNavItemActive(pathname: string, item: ProfileMenuItem): boolean {
  if (!item.href) return false;
  if (item.id === "orders") {
    return (
      pathname === item.href ||
      pathname === "/orders" ||
      pathname.startsWith("/orders/")
    );
  }
  return pathname === item.href;
}

function ProfileNavRow({ item, pathname }: { item: ProfileMenuItem; pathname: string }) {
  const interactive =
    item.interactive !== false && Boolean(item.href || item.external || item.onClick);
  const active = interactive && profileNavItemActive(pathname, item);
  const className = cn(
    "flex h-[72px] w-full items-center gap-3 px-4 text-sm font-medium",
    interactive &&
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
    active
      ? "bg-nav-active text-foreground"
      : interactive
        ? "text-foreground hover:bg-surface-hover"
        : "text-foreground",
  );

  const rowContent = (
    <>
      <span
        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
        aria-hidden
      >
        <ProfileMenuIcon id={item.id} size={22} />
      </span>
      <span className="min-w-0 flex-1 truncate text-left">{item.label}</span>
      {item.trailing ? (
        <span className="shrink-0 text-sm text-muted-foreground">{item.trailing}</span>
      ) : null}
      {interactive ? (
        <CaretRight
          size={22}
          weight="bold"
          className="shrink-0 text-muted-foreground"
          aria-hidden
        />
      ) : null}
    </>
  );

  if (item.onClick) {
    return (
      <button type="button" className={className} onClick={item.onClick}>
        {rowContent}
      </button>
    );
  }

  if (item.external && item.href) {
    return (
      <button type="button" className={className} onClick={() => openTelegramContactLink(item.href!)}>
        {rowContent}
      </button>
    );
  }

  if (!item.href || !interactive) {
    return (
      <div className={className} aria-disabled={!interactive}>
        {rowContent}
      </div>
    );
  }

  return (
    <LocalizedLink
      href={item.href}
      prefetch={!item.newTab}
      target={item.newTab ? "_blank" : undefined}
      rel={item.newTab ? "opener" : undefined}
      className={className}
      aria-current={active ? "page" : undefined}
    >
      {rowContent}
    </LocalizedLink>
  );
}