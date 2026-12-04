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
  const { user } = useAuth();
  const { openSignIn } = useTelegramSignIn();
  const needsSignIn = !user && !isTelegramMiniApp() && isShopProtectedPath(pathname);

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