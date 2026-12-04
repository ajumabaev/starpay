"use client";

import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/cn";
import { dictionaries } from "@/lib/i18n";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

export function ProfileSignOutButton({ className }: { className?: string }) {
  const { user, locale, signOut, sessionRestorePending } = useAuth();
  const t = dictionaries[locale];
  const router = useLocalizedRouter();
  const [busy, setBusy] = useState(false);

  if (isTelegramMiniApp() || !user || sessionRestorePending) return null;

  const onLogout = () => {
    setBusy(true);
    void (async () => {
      try {
        await apiFetch("/auth/logout", { method: "POST", skipAuthRefresh: true });
      } catch {
        /* clear client state anyway */
      }
      signOut();
      router.replace("/shop");
    })().finally(() => setBusy(false));
  };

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
      onClick={onLogout}
    >
      {t.profileSignOut}
    </button>
  );
}