import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ShopAuthGate } from "@/components/auth/shop-auth-gate";
import { TelegramSignInProvider } from "@/components/auth/telegram-sign-in-provider";
import { AppShell } from "@/components/layout/app-shell";
import { isLocale, type Locale } from "@/lib/i18n/locale";

/** Everything in the shop sits behind the auth gate — keep it out of the index. */
export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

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
        <ShopAuthGate>{children}</ShopAuthGate>
      </AppShell>
    </TelegramSignInProvider>
  );
}