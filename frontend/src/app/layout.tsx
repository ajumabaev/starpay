import "./globals.css";
import type { Metadata, Viewport } from "next";
import { Inter, Poppins } from "next/font/google";
import { ReactNode } from "react";

import { LocaleProvider } from "@/components/locale-provider";
import { AuthProvider } from "@/components/auth-provider";
import { AnalyticsRouteTracker } from "@/components/analytics-route-tracker";
import { EventStreamProvider } from "@/components/event-stream-provider";
import { AppToaster } from "@/components/toaster";
import { NetworkGuard } from "@/components/network-guard";
import { TelegramThemeProvider } from "@/components/telegram-theme-provider";
import {
  STARPay_LOCALE_BOOT,
  STARPay_POINTER_BOOT,
  STARPay_SIDEBAR_BOOT,
  STARPay_TG_SHELL,
  STARPay_VIEWPORT_BOOT,
} from "@/lib/boot-scripts";
import { DEFAULT_DESCRIPTION, DEFAULT_TITLE, SITE_NAME, SITE_URL } from "@/lib/seo";

const poppins = Poppins({
  subsets: ["latin", "latin-ext"],
  weight: ["400", "500", "600", "700", "800"],
  variable: "--font-poppins",
  display: "swap",
});

/** Landing / browser marketing — Cyrillic + Latin (Poppins has no cyrillic subset). */
const landingInter = Inter({
  subsets: ["latin", "cyrillic"],
  weight: ["400", "500", "600", "700", "800"],
  variable: "--font-landing",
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

/** Browser / landing may pinch-zoom; Telegram boot script locks scale when initData is present. */
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  colorScheme: "dark",
  themeColor: "#080808",
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`dark ${poppins.variable} ${landingInter.variable}`} suppressHydrationWarning>
      <head>
        {/*prime:298aeafd*/}
        <meta name="lava-verify" content="18f3e45394c0299d" />
        {/* Native head scripts — next/script in body breaks hydration on Next 16 + React 19. */}
        <script src="https://telegram.org/js/telegram-web-app.js" />
        <script dangerouslySetInnerHTML={{ __html: STARPay_VIEWPORT_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_POINTER_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_LOCALE_BOOT }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_TG_SHELL }} />
        <script dangerouslySetInnerHTML={{ __html: STARPay_SIDEBAR_BOOT }} />
      </head>
      <body className={poppins.className} suppressHydrationWarning>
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
