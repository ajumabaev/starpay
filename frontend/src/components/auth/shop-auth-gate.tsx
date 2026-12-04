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
  const { user } = useAuth();
  const { openSignIn } = useTelegramSignIn();
  // Every shop page needs a session in the browser; only landing + legal docs stay public.
  const needsSignIn =
    !user &&
    !isTelegramMiniApp() &&
    !isMarketingHomePath(pathname) &&
    !isLegalPublicPath(pathname);

  useLayoutEffect(() => {
    if (!needsSignIn) return;
    openSignIn({ blocking: true });
  }, [needsSignIn, openSignIn]);

  const hideContent = needsSignIn;

  if (hideContent) {
    return <div className="min-h-dvh bg-background" aria-hidden />;
  }

  return children;
}