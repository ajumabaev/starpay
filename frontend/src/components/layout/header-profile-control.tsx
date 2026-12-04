"use client";

import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { DesktopAccountMenu } from "@/components/profile/desktop-account-menu";
import { LocalizedLink } from "@/components/ui/localized-link";
import { UserAvatar } from "@/components/ui/user-avatar";
import { cn } from "@/lib/cn";
import { useBrowserDesktopShell } from "@/lib/hooks/use-browser-desktop-shell";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

type HeaderProfileControlProps = {
  photoUrl: string | null;
  name: string;
  label: string;
  className?: string;
};

export function HeaderProfileControl({
  photoUrl,
  name,
  label,
  className,
}: HeaderProfileControlProps) {
  const { user, sessionRestorePending } = useAuth();
  const { openSignIn } = useTelegramSignIn();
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
          <UserAvatar photoUrl={photoUrl} name={name} className="h-full w-full rounded-full" />
        </button>
        <DesktopAccountMenu
          open={menuOpen}
          displayName={name}
          onClose={() => setMenuOpen(false)}
        />
      </div>
    );
  }

  if (user || isTelegramMiniApp()) {
    return (
      <LocalizedLink
        href="/profile"
        prefetch
        data-onboard="header-profile"
        className={controlClass}
        aria-label={label}
      >
        <UserAvatar photoUrl={photoUrl} name={name} className="h-full w-full rounded-full" />
      </LocalizedLink>
    );
  }

  return (
    <button
      type="button"
      data-onboard="header-profile"
      className={cn(controlClass, "bg-surface")}
      aria-label={label}
      onClick={() => {
        if (!sessionRestorePending) openSignIn({ blocking: true });
      }}
    >
      <UserAvatar photoUrl={null} name="" className="h-full w-full rounded-full" />
    </button>
  );
}