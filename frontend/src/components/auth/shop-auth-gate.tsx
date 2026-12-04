"use client";

import { useLayoutEffect, type ReactNode } from "react";
import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { stripLocale } from "@/lib/i18n/locale";
import { isShopProtectedPath } from "@/lib/shop-protected-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";

export function ShopAuthGate({ children }: { children: ReactNode }) {
  const pathname = stripLocale(usePathname() || "/");
  const { user, sessionRestorePending } = useAuth();
  const { openSignIn } = useTelegramSignIn();

  useLayoutEffect(() => {
    if (isTelegramMiniApp()) return;
    if (user) return;
    if (sessionRestorePending) return;
    if (!isShopProtectedPath(pathname)) return;
    openSignIn({ blocking: true });
  }, [openSignIn, pathname, sessionRestorePending, user]);

  const hideContent =
    !user &&
    !sessionRestorePending &&
    !isTelegramMiniApp() &&
    isShopProtectedPath(pathname);

  if (hideContent) {
    return <div className="min-h-dvh bg-background" aria-hidden />;
  }

  return children;
}