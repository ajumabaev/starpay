"use client";

import Script from "next/script";
import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";

import { GOOGLE_ANALYTICS_ID, gtagPageView } from "@/lib/google-analytics";

const INIT_SCRIPT = (id: string) => `
window.dataLayer = window.dataLayer || [];
function gtag(){dataLayer.push(arguments);}
gtag('js', new Date());
gtag('config', '${id}', { anonymize_ip: true, send_page_view: false });
`;

/** Loads GA4 only when NEXT_PUBLIC_GOOGLE_ANALYTICS_ID is set. SPA page views follow pathname changes. */
export function GoogleAnalytics() {
  const pathname = usePathname();
  const firstRender = useRef(true);

  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    if (pathname) gtagPageView(pathname);
  }, [pathname]);

  if (!GOOGLE_ANALYTICS_ID) return null;

  return (
    <>
      <Script
        src={`https://www.googletagmanager.com/gtag/js?id=${GOOGLE_ANALYTICS_ID}`}
        strategy="afterInteractive"
      />
      <Script id="gtag-init" strategy="afterInteractive">
        {INIT_SCRIPT(GOOGLE_ANALYTICS_ID)}
      </Script>
    </>
  );
}
