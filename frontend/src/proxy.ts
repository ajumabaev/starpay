import { NextResponse, type NextRequest } from "next/server";

import type { AppLanguageId } from "@/lib/i18n/locale";
import {
  DEFAULT_LOCALE,
  LOCALE_COOKIE,
  getLocaleFromPathname,
  isLocale,
} from "@/lib/i18n/locale";
import { isPrivateAppPath, LOCALE_REQUEST_HEADER } from "@/lib/seo";

function parseAcceptLanguage(header: string | null): AppLanguageId | null {
  if (!header) return null;

  const candidates = header
    .split(",")
    .map((part) => {
      const [tag, ...params] = part.trim().split(";");
      const qParam = params.find((param) => param.trim().startsWith("q="));
      const quality = qParam ? Number.parseFloat(qParam.trim().slice(2)) : 1;
      return { tag: tag.trim().toLowerCase(), quality: Number.isNaN(quality) ? 0 : quality };
    })
    .sort((a, b) => b.quality - a.quality);

  for (const { tag } of candidates) {
    const base = tag.split("-")[0];
    if (isLocale(base)) return base;
  }
  return null;
}

function detectLocale(request: NextRequest): AppLanguageId {
  const cookie = request.cookies.get(LOCALE_COOKIE)?.value;
  if (isLocale(cookie)) return cookie;
  return parseAcceptLanguage(request.headers.get("accept-language")) ?? DEFAULT_LOCALE;
}

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  if (
    pathname.startsWith("/api") ||
    pathname.startsWith("/_next") ||
    pathname === "/healthz" ||
    pathname === "/manifest.webmanifest" ||
    pathname.includes(".")
  ) {
    return NextResponse.next();
  }

  const pathLocale = getLocaleFromPathname(pathname);
  if (pathLocale) {
    // Duplicate of the landing at the locale root — one canonical URL only.
    if (pathname === `/${pathLocale}/marketing` || pathname === `/${pathLocale}/marketing/`) {
      const url = request.nextUrl.clone();
      url.pathname = `/${pathLocale}`;
      return NextResponse.redirect(url, 308);
    }

    // The root layout reads this to render <html lang> on the server.
    const requestHeaders = new Headers(request.headers);
    requestHeaders.set(LOCALE_REQUEST_HEADER, pathLocale);
    const response = NextResponse.next({ request: { headers: requestHeaders } });
    if (isPrivateAppPath(pathname)) {
      response.headers.set("X-Robots-Tag", "noindex, nofollow");
    }
    return response;
  }

  const locale = detectLocale(request);
  const url = request.nextUrl.clone();
  url.pathname = pathname === "/" ? `/${locale}` : `/${locale}${pathname}`;
  return NextResponse.redirect(url, 307);
}

export const config = {
  matcher: ["/((?!api|_next/static|_next/image|healthz).*)"],
};
