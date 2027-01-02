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
import { apiFetch } from "@/lib/api";
import { dictionaries } from "@/lib/i18n";
import { cn } from "@/lib/cn";

type TelegramSignInContextValue = {
  openSignIn: (opts?: { blocking?: boolean }) => void;
  /** Shop auth gate: while true the sheet is open and cannot be dismissed, whatever else asks for it. */
  setGateRequired: (required: boolean) => void;
};

const TelegramSignInContext = createContext<TelegramSignInContextValue | null>(null);

export function TelegramSignInProvider({ children }: { children: ReactNode }) {
  const { user, locale, publicConfig, updateMe, refreshMe } = useAuth();
  const t = dictionaries[locale];
  const [open, setOpen] = useState(false);
  const [blocking, setBlocking] = useState(false);
  const [gateRequired, setGateRequired] = useState(false);
  const [fetchedBotUsername, setFetchedBotUsername] = useState("");
  const botUsername = publicConfig?.bot_username || fetchedBotUsername;
  const sheetOpen = !user && (open || gateRequired);

  const openSignIn = useCallback((opts?: { blocking?: boolean }) => {
    if (user) return;
    setBlocking(Boolean(opts?.blocking));
    setOpen(true);
  }, [user]);

  const closeSignIn = useCallback(() => {
    if (blocking || gateRequired) return;
    setOpen(false);
  }, [blocking, gateRequired]);

  // The boot-time config can fail while the page still works — without the bot name the widget
  // cannot render and the gate would look empty. Keep asking until we have it.
  useEffect(() => {
    if (!sheetOpen || botUsername) return;
    let cancelled = false;
    let timer: number | null = null;
    const load = () => {
      void apiFetch<{ bot_username?: string | null }>("/public/config", { skipAuthRefresh: true })
        .then((config) => {
          if (cancelled) return;
          if (config.bot_username) setFetchedBotUsername(config.bot_username);
          else timer = window.setTimeout(load, 3_000);
        })
        .catch(() => {
          if (!cancelled) timer = window.setTimeout(load, 3_000);
        });
    };
    load();
    return () => {
      cancelled = true;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [sheetOpen, botUsername]);

  useEffect(() => {
    if (!open) return;
    if (user) setOpen(false);
  }, [open, user]);

  const handleSignedIn = useCallback(
    (me: Me) => {
      updateMe(me);
      setBlocking(false);
      setOpen(false);
      void refreshMe().catch(() => undefined);
    },
    [refreshMe, updateMe],
  );

  const value = useMemo(() => ({ openSignIn, setGateRequired }), [openSignIn]);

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
        open={sheetOpen}
        onClose={closeSignIn}
        title={t.profileSignInTitle}
        dismissible={!blocking && !gateRequired}
        bodyClassName="flex flex-col items-center gap-4 pb-2"
      >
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