import "./globals.css";
import type { Metadata, Viewport } from "next";
import { Poppins } from "next/font/google";
import Script from "next/script";
import { ReactNode } from "react";

import { LocaleProvider } from "@/components/locale-provider";
import { AuthProvider } from "@/components/auth-provider";
import { AnalyticsRouteTracker } from "@/components/analytics-route-tracker";
import { EventStreamProvider } from "@/components/event-stream-provider";
import { AppToaster } from "@/components/toaster";
import { NetworkGuard } from "@/components/network-guard";
import { TelegramThemeProvider } from "@/components/telegram-theme-provider";
import { DEFAULT_DESCRIPTION, DEFAULT_TITLE, SITE_NAME, SITE_URL } from "@/lib/seo";

const poppins = Poppins({
  subsets: ["latin", "latin-ext"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-poppins",
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: DEFAULT_TITLE,
    template: `%s — ${SITE_NAME}`,
  },
  description: DEFAULT_DESCRIPTION,
  applicationName: SITE_NAME,
  appleWebApp: {
    title: SITE_NAME,
  },
  openGraph: {
    type: "website",
    siteName: SITE_NAME,
    title: DEFAULT_TITLE,
    description: DEFAULT_DESCRIPTION,
  },
  twitter: {
    card: "summary_large_image",
    title: DEFAULT_TITLE,
    description: DEFAULT_DESCRIPTION,
  },
  robots: {
    index: true,
    follow: true,
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  minimumScale: 1,
  maximumScale: 1,
  userScalable: false,
  colorScheme: "dark",
  themeColor: "#080808",
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`dark ${poppins.variable}`} suppressHydrationWarning>
      <body className={poppins.className} suppressHydrationWarning>
        <Script src="https://telegram.org/js/telegram-web-app.js" strategy="beforeInteractive" />
        <Script id="starpay-tg-shell" strategy="beforeInteractive">
          {`(function(){var compactDone=false;function atLeast(t,v){try{return t.isVersionAtLeast&&t.isVersionAtLeast(v)}catch(e){return false}}function m(){try{var t=window.Telegram&&window.Telegram.WebApp;if(!t)return;document.documentElement.classList.add("tg-webapp");t.setHeaderColor&&t.setHeaderColor("#080808");t.setBackgroundColor&&t.setBackgroundColor("#080808");t.setBottomBarColor&&t.setBottomBarColor("#080808");t.ready&&t.ready();if(!compactDone){if(atLeast(t,"7.7")&&t.disableVerticalSwipes)t.disableVerticalSwipes();if(atLeast(t,"8.0")&&t.isFullscreen&&t.exitFullscreen)t.exitFullscreen();compactDone=true}}catch(e){}}m();setTimeout(m,0);setTimeout(m,250);setTimeout(m,1000);})();`}
        </Script>
        <TelegramThemeProvider />
        <LocaleProvider>
          <NetworkGuard>
            <AuthProvider>
              <EventStreamProvider>
                <AnalyticsRouteTracker />
                <AppToaster />
                {children}
              </EventStreamProvider>
            </AuthProvider>
          </NetworkGuard>
        </LocaleProvider>
      </body>
    </html>
  );
}
