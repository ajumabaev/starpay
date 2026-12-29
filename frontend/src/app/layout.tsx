import "./globals.css";
import type { Metadata, Viewport } from "next";
import { Poppins } from "next/font/google";
import { headers } from "next/headers";
import { ReactNode } from "react";

import { LocaleProvider } from "@/components/locale-provider";
import { AuthProvider } from "@/components/auth-provider";
import { AnalyticsRouteTracker } from "@/components/analytics-route-tracker";
import { PwaInstallReporter } from "@/components/pwa-install-reporter";
import { GoogleAnalytics } from "@/components/analytics/google-analytics";
import { EventStreamProvider } from "@/components/event-stream-provider";
import { AppToaster } from "@/components/toaster";
import { NetworkGuard } from "@/components/network-guard";
import { AppThemeProvider } from "@/components/app-theme-provider";
import { TelegramThemeProvider } from "@/components/telegram-theme-provider";
import {
  STARPay_LOCALE_BOOT,
  STARPay_POINTER_BOOT,
  STARPay_SIDEBAR_BOOT,
  STARPay_TG_LOADER,
  STARPay_TG_LOADER_CLEANUP,
  STARPay_MINI_APP_REDIRECT_BOOT,
  STARPay_PWA_INSTALL_BOOT,
  STARPay_THEME_BOOT,
  STARPay_TG_SHELL,
  STARPay_VIEWPORT_BOOT,
} from "@/lib/boot-scripts";
import { DEFAULT_LOCALE, isKnownLanguage } from "@/lib/i18n/locale";
import { LOCALE_REQUEST_HEADER, SEO_VERIFICATION, SITE_NAME, SITE_URL } from "@/lib/seo";
import { getLandingSeoCopy } from "@/lib/seo-copy";

const poppins = Poppins({
  subsets: ["latin", "latin-ext"],
  weight: ["400", "600", "700"],
  variable: "--font-poppins",
  display: "swap",
});

const defaultCopy = getLandingSeoCopy("en");

/** Fallbacks only — pages (landing, legal) set their own localized metadata. */
export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: defaultCopy.title,
    template: `%s, ${SITE_NAME}`,
  },
  description: defaultCopy.description,
  applicationName: SITE_NAME,
  verification: SEO_VERIFICATION,
  appleWebApp: {
    title: SITE_NAME,
  },
  openGraph: {
    type: "website",
    siteName: SITE_NAME,
    title: defaultCopy.title,
    description: defaultCopy.description,
  },
  twitter: {
    card: "summary_large_image",
    title: defaultCopy.title,
    description: defaultCopy.description,
  },
  robots: {
    index: true,
    follow: true,
  },
};

/** Browser / landing may pinch-zoom; Telegram boot script locks scale when initData is present. */
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  colorScheme: "light dark",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f4f3ef" },
    { media: "(prefers-color-scheme: dark)", color: "#080808" },
  ],
  viewportFit: "cover",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  // proxy.ts stamps the URL locale on the request so crawlers get the right <html lang>.
  const requestLocale = (await headers()).get(LOCALE_REQUEST_HEADER);
  const lang = isKnownLanguage(requestLocale) ? requestLocale : DEFAULT_LOCALE;

  return (
    <html lang={lang} className={poppins.variable} suppressHydrationWarning>
      <head>
        {/*prime:298aeafd*/}
        <meta name="lava-verify" content="18f3e45394c0299d" />
        <link rel="dns-prefetch" href="https://telegram.org" />
        <link rel="preconnect" href="https://telegram.org" />
        {/* Native head scripts — next/script in body breaks hydration on Next 16 + React 19. */}
        <script dangerouslySetInnerHTML={{ __html: STARPay_TG_LOADER }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_TG_LOADER_CLEANUP }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_MINI_APP_REDIRECT_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_PWA_INSTALL_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_VIEWPORT_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_POINTER_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_LOCALE_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_THEME_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_TG_SHELL }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_SIDEBAR_BOOT }} />
      </head>
      <body className={poppins.className} suppressHydrationWarning>
        <TelegramThemeProvider />
        <LocaleProvider>
          <NetworkGuard>
            <AuthProvider>
              <AppThemeProvider />
              <EventStreamProvider>
                <AnalyticsRouteTracker />
                <PwaInstallReporter />
                <GoogleAnalytics />
                {children}
                <div
                  id="starpay-toast-root"
                  className="pointer-events-none fixed inset-0 z-[200]"
                  aria-hidden
                />
                <AppToaster />
              </EventStreamProvider>
            </AuthProvider>
          </NetworkGuard>
        </LocaleProvider>
      </body>
    </html>
  );
}
