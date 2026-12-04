"use client";

import { useAuth } from "@/components/auth-provider";
import { cn } from "@/lib/cn";
import { useBrowserSignOut } from "@/lib/hooks/use-browser-sign-out";
import { dictionaries } from "@/lib/i18n";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

export function ProfileSignOutButton({ className }: { className?: string }) {
  const { user, locale, sessionRestorePending } = useAuth();
  const t = dictionaries[locale];
  const { busy, signOut } = useBrowserSignOut();

  if (isTelegramMiniApp() || !user || sessionRestorePending) return null;

  return (
    <button
      type="button"
      className={cn(
        "flex h-12 w-full items-center justify-center rounded-full",
        "bg-destructive/10 text-sm font-semibold text-destructive",
        "transition active:scale-[0.99]",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        "disabled:opacity-60",
        className,
      )}
      disabled={busy}
      onClick={() => void signOut()}
    >
      {t.profileSignOut}
    </button>
  );
}