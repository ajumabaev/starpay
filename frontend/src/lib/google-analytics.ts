/** Google Analytics 4 measurement ID (G-XXXXXXXXXX), baked in at build time. */
const GA_ID = (process.env.NEXT_PUBLIC_GOOGLE_ANALYTICS_ID || "").trim();

export const GOOGLE_ANALYTICS_ID = /^G-[A-Z0-9]{4,}$/.test(GA_ID) ? GA_ID : null;

export function gtagPageView(pathname: string) {
  if (typeof window === "undefined" || !GOOGLE_ANALYTICS_ID) return;
  const w = window as Window & { gtag?: (...args: unknown[]) => void };
  w.gtag?.("event", "page_view", {
    page_path: pathname,
    page_location: `${window.location.origin}${pathname}`,
    page_title: document.title,
  });
}
