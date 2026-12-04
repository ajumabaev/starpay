"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import type { Me } from "@/components/auth-provider";
import { useAuth } from "@/components/auth-provider";
import { TelegramLoginButton } from "@/components/auth/telegram-login-button";
import { ActionSheet } from "@/components/ui/action-sheet";
import { LocalizedLink } from "@/components/ui/localized-link";
import { dictionaries } from "@/lib/i18n";
import { cn } from "@/lib/cn";

type TelegramSignInContextValue = {
  openSignIn: (opts?: { blocking?: boolean }) => void;
};

const TelegramSignInContext = createContext<TelegramSignInContextValue | null>(null);

export function TelegramSignInProvider({ children }: { children: ReactNode }) {
  const { user, locale, publicConfig, updateMe, refreshMe, sessionRestorePending } = useAuth();
  const t = dictionaries[locale];
  const [open, setOpen] = useState(false);
  const [blocking, setBlocking] = useState(false);
  const botUsername = publicConfig?.bot_username ?? "";

  const openSignIn = useCallback((opts?: { blocking?: boolean }) => {
    if (user) return;
    if (sessionRestorePending) return;
    setBlocking(Boolean(opts?.blocking));
    setOpen(true);
  }, [user, sessionRestorePending]);

  const closeSignIn = useCallback(() => {
    if (blocking) return;
    setOpen(false);
  }, [blocking]);

  useEffect(() => {
    if (!open) return;
    if (user) setOpen(false);
  }, [open, user]);

  const handleSignedIn = useCallback(
    (me: Me) => {
      updateMe(me);
      setBlocking(false);
      setOpen(false);
      void refreshMe();
    },
    [refreshMe, updateMe],
  );

  const value = useMemo(() => ({ openSignIn }), [openSignIn]);

  const legalFooter = (
    <p className="text-center text-[12px] leading-relaxed text-muted-foreground">
      {t.profileSignInLegalPrefix}{" "}
      <LocalizedLink href="/legal/privacy" className={cn("font-medium text-foreground underline")}>
        {t.landingFooterPrivacy}
      </LocalizedLink>
      {", "}
      <LocalizedLink href="/legal/terms" className={cn("font-medium text-foreground underline")}>
        {t.landingFooterTerms}
      </LocalizedLink>
      .
    </p>
  );

  return (
    <TelegramSignInContext.Provider value={value}>
      {children}
      <ActionSheet
        open={open}
        onClose={closeSignIn}
        title={t.profileSignInTitle}
        dismissible={!blocking}
        bodyClassName="flex flex-col items-center gap-4 pb-2"
      >
        <p className="text-center text-sm text-muted-foreground">{t.profileSignInRequired}</p>
        {botUsername ? (
          <TelegramLoginButton botUsername={botUsername} onSignedIn={handleSignedIn} />
        ) : (
          <p className="text-sm text-muted-foreground">…</p>
        )}
        {legalFooter}
      </ActionSheet>
    </TelegramSignInContext.Provider>
  );
}

export function useTelegramSignIn(): TelegramSignInContextValue {
  const ctx = useContext(TelegramSignInContext);
  if (!ctx) {
    throw new Error("useTelegramSignIn must be used within TelegramSignInProvider");
  }
  return ctx;
}