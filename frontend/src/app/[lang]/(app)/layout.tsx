import type { ReactNode } from "react";

import { ShopAuthGate } from "@/components/auth/shop-auth-gate";
import { TelegramMiniAppRedirect } from "@/components/auth/telegram-mini-app-redirect";
import { TelegramSignInProvider } from "@/components/auth/telegram-sign-in-provider";
import { AppShell } from "@/components/layout/app-shell";
import { isLocale, type Locale } from "@/lib/i18n/locale";

export default async function ShopAppLayout({
  children,
  params,
}: Readonly<{
  children: ReactNode;
  params: Promise<{ lang: string }>;
}>) {
  const { lang } = await params;
  const locale = isLocale(lang) ? (lang as Locale) : "en";

  return (
    <TelegramSignInProvider>
      <AppShell initialLanguage={locale}>
        <TelegramMiniAppRedirect />
        <ShopAuthGate>{children}</ShopAuthGate>
      </AppShell>
    </TelegramSignInProvider>
  );
}