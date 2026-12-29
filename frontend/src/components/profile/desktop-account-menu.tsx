"use client";

import { SignOut } from "@phosphor-icons/react";
import { useEffect, useId, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import { ProfileMenuIcon } from "@/components/profile/profile-menu-icon";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { useBrowserSignOut } from "@/lib/hooks/use-browser-sign-out";
import { useProfileMenuItems, type ProfileMenuItem } from "@/lib/hooks/use-profile-menu-items";
import { dictionaries } from "@/lib/i18n";
import { claimOverlay, releaseOverlay } from "@/lib/overlay-store";
import { openTelegramContactLink } from "@/lib/telegram-channel";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

type DesktopAccountMenuProps = {
  open: boolean;
  displayName: string;
  onClose: () => void;
};

function MenuRow({
  item,
  onNavigate,
}: {
  item: ProfileMenuItem;
  onNavigate: () => void;
}) {
  const interactive =
    item.interactive !== false && Boolean(item.href || item.external || item.onClick);
  const className = cn(
    "flex w-full min-h-10 items-center gap-2.5 rounded-full px-3 text-left text-sm font-medium transition-colors",
    interactive
      ? "text-foreground hover:bg-surface-hover"
      : "text-foreground",
  );

  const inner = (
    <>
      <span className="flex h-5 w-5 shrink-0 items-center justify-center text-foreground">
        <ProfileMenuIcon id={item.id} size={18} />
      </span>
      <span className="min-w-0 flex-1 truncate">{item.label}</span>
      {item.trailing ? (
        <span className="shrink-0 text-xs text-muted-foreground">{item.trailing}</span>
      ) : null}
    </>
  );

  if (item.onClick) {
    return (
      <button
        type="button"
        className={className}
        onClick={() => {
          item.onClick?.();
          onNavigate();
        }}
      >
        {inner}
      </button>
    );
  }

  if (item.external && item.href) {
    return (
      <button
        type="button"
        className={className}
        onClick={() => {
          openTelegramContactLink(item.href!);
          onNavigate();
        }}
      >
        {inner}
      </button>
    );
  }

  if (!item.href || !interactive) {
    return (
      <div className={className} aria-disabled={!interactive}>
        {inner}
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
      onClick={onNavigate}
    >
      {inner}
    </LocalizedLink>
  );
}

export function DesktopAccountMenu({ open, displayName, onClose }: DesktopAccountMenuProps) {
  const overlayId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  const { locale, user, sessionRestorePending } = useAuth();
  const t = dictionaries[locale];
  const { quickAccessItems, accountItems, settingsItem, installItem, subPending } = useProfileMenuItems();
  const { busy: logoutBusy, signOut } = useBrowserSignOut();

  useEffect(() => {
    if (!open) {
      releaseOverlay(overlayId);
      return;
    }
    claimOverlay(overlayId);
    return () => releaseOverlay(overlayId);
  }, [open, overlayId]);

  useEffect(() => {
    if (!open) return;

    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (panelRef.current?.contains(target)) return;
      const trigger = document.getElementById("starpay-account-trigger");
      if (trigger?.contains(target)) return;
      onClose();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };

    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  const showSignOut = Boolean(user) && !isTelegramMiniApp() && !sessionRestorePending;

  const flatItems: ProfileMenuItem[] = [
    ...quickAccessItems,
    ...accountItems,
    ...(installItem ? [installItem] : []),
    settingsItem,
  ];

  return (
    <div
      ref={panelRef}
      id="starpay-account-panel"
      role="dialog"
      aria-label={displayName}
      className={cn(
        "absolute right-0 top-[calc(100%+0.5rem)] z-50 w-[min(100vw-1.5rem,17rem)] overflow-hidden",
        "rounded-[18px] border border-border-subtle bg-header shadow-[var(--float-panel-shadow)]",
      )}
    >
      <div className="border-b border-border-subtle px-4 py-3">
        <p className="truncate text-sm font-semibold text-foreground">{displayName}</p>
      </div>
      <div className="px-1 py-2">
        {subPending ? (
          <div className="min-h-10 px-3 py-2 text-sm text-muted-foreground">…</div>
        ) : null}
        {flatItems.map((item) => (
          <MenuRow key={item.id} item={item} onNavigate={onClose} />
        ))}
        {showSignOut ? (
          <>
            <div className="my-1 border-t border-border-subtle" role="separator" />
            <button
              type="button"
              className={cn(
                "flex w-full min-h-10 items-center gap-2.5 rounded-full px-3 text-left text-sm font-medium",
                "text-destructive transition-colors hover:bg-destructive/10",
                "disabled:opacity-60",
              )}
              disabled={logoutBusy}
              onClick={() => void signOut()}
            >
              <SignOut className="h-4 w-4 shrink-0" aria-hidden />
              {t.profileSignOut}
            </button>
          </>
        ) : null}
      </div>
    </div>
  );
}