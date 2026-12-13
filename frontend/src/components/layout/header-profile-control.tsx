"use client";

import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { DesktopAccountMenu } from "@/components/profile/desktop-account-menu";
import { LocalizedLink } from "@/components/ui/localized-link";
import { UserAvatar } from "@/components/ui/user-avatar";
import { cn } from "@/lib/cn";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

type HeaderProfileControlProps = {
  photoUrl: string | null;
  fallbackPhotoUrl?: string | null;
  name: string;
  label: string;
  className?: string;
};

export function HeaderProfileControl({
  photoUrl,
  fallbackPhotoUrl,
  name,
  label,
  className,
}: HeaderProfileControlProps) {
  const { user, photoThumbUrl, initDataPhotoUrl, telegramPhotoUrl } = useAuth();
  const initDataPrimary = Boolean(initDataPhotoUrl && isTelegramMiniApp());
  const avatarThumb = initDataPrimary ? null : photoThumbUrl;
  const avatarFallback = initDataPrimary ? null : fallbackPhotoUrl ?? telegramPhotoUrl;
  const desktopBrowser = useBrowserDesktopShell();
  const useAccountLayer = desktopBrowser && Boolean(user) && !isTelegramMiniApp();
  const [menuOpen, setMenuOpen] = useState(false);

  const controlClass = cn(
    "flex h-[var(--header-control-size)] w-[var(--header-control-size)] shrink-0",
    "items-center justify-center overflow-hidden rounded-full",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
    className,
  );

  if (useAccountLayer) {
    return (
      <div className="relative shrink-0" id="starpay-account-trigger">
        <button
          type="button"
          data-onboard="header-profile"
          className={controlClass}
          aria-label={label}
          aria-expanded={menuOpen}
          aria-haspopup="dialog"
          aria-controls="starpay-account-panel"
          onClick={() => setMenuOpen((prev) => !prev)}
        >
          <UserAvatar
            photoUrl={photoUrl}
            photoThumbUrl={avatarThumb}
            fallbackPhotoUrl={avatarFallback}
            initDataPrimary={initDataPrimary}
            name={name}
            className="h-full w-full rounded-full"
            sizes="40px"
          />
        </button>
        <DesktopAccountMenu
          open={menuOpen}
          displayName={name}
          onClose={() => setMenuOpen(false)}
        />
      </div>
    );
  }

  // Guests (open web, signed out) get no profile button — the auth gate owns sign-in.
  if (!user && !isTelegramMiniApp()) return null;

  return (
    <LocalizedLink
      href="/profile"
      prefetch
      data-onboard="header-profile"
      className={controlClass}
      aria-label={label}
    >
      <UserAvatar
        photoUrl={photoUrl}
        photoThumbUrl={avatarThumb}
        fallbackPhotoUrl={avatarFallback}
        initDataPrimary={initDataPrimary}
        name={name}
        className="h-full w-full rounded-full"
        sizes="40px"
      />
    </LocalizedLink>
  );
}