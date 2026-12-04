"use client";

import { useLayoutEffect, type ReactNode } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { stripLocale } from "@/lib/i18n/locale";
import { isLegalPublicPath, isMarketingHomePath } from "@/lib/public-web-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

export function ShopAuthGate({ children }: { children: ReactNode }) {
  const pathname = stripLocale(usePathname() || "/");
  const { user, sessionRestorePending } = useAuth();
  const { setGateRequired } = useTelegramSignIn();
  // Every page needs a session in the browser; only the landing and legal docs stay public.
  const guestOnProtectedPage =
    !user &&
    !isTelegramMiniApp() &&
    !isMarketingHomePath(pathname) &&
    !isLegalPublicPath(pathname);
  // Cookie restore in progress: hold the content back but do not flash the sheet yet.
  const needsSignIn = guestOnProtectedPage && !sessionRestorePending;

  // Level-triggered (not "open once"): the sheet stays up for as long as the guest is here,
  // whoever else opens, closes or re-opens it.
  useLayoutEffect(() => {
    setGateRequired(needsSignIn);
    return () => setGateRequired(false);
  }, [needsSignIn, setGateRequired]);

  if (guestOnProtectedPage) {
    return <div className="min-h-dvh bg-background" aria-hidden />;
  }

  return children;
}