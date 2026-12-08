import { inflate } from "pako";

import { canonicalStoreMediaUrl } from "@/lib/store-media-url";

const lottieCache = new Map<string, Promise<object | null>>();
const lottieResolved = new Map<string, object>();
/** Permanent upstream 404s — do not refetch this session. */
const lottieGone = new Set<string>();

/** Upgrade http→https and keep absolute / same-origin relative media URLs fetchable. */
export function ensureHttpsMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  const canonical = canonicalStoreMediaUrl(trimmed);
  if (canonical.startsWith("https://") || canonical.startsWith("data:")) {
    return canonical;
  }
  if (canonical.startsWith("http://")) {
    return `https://${canonical.slice("http://".length)}`;
  }
  // Django MEDIA_URL paths ("/media/…") — resolve against the current origin
  // (Caddy or Next rewrite proxies them to the backend).
  if (canonical.startsWith("/")) {
    if (typeof window === "undefined") return canonical;
    return `${window.location.origin}${canonical}`;
  }
  return canonical;
}

const GIFT_TGS_ON_CDN = /\/gift_(\d+)\.tgs$/i;

/**
 * Lottie loader uses fetch(); R2 CDN often has no CORS — decode via same-origin gift proxy.
 */
export function lottieFetchUrl(url: string | null | undefined): string | null {
  const safeUrl = ensureHttpsMediaUrl(url);
  if (!safeUrl || typeof window === "undefined") return safeUrl;

  let parsed: URL;
  try {
    parsed = new URL(safeUrl);
  } catch {
    return safeUrl;
  }

  if (parsed.origin === window.location.origin) {
    return safeUrl;
  }

  const match = parsed.pathname.match(GIFT_TGS_ON_CDN);
  if (match) {
    return `${window.location.origin}/api/gifts/${match[1]}/animated`;
  }

  return safeUrl;
}

/** One cache entry per gift whether the caller passed CDN or /api URL. */
function lottieCacheKey(url: string | null | undefined): string | null {
  const fetchUrl = lottieFetchUrl(ensureHttpsMediaUrl(url));
  if (!fetchUrl) return null;
  const api = fetchUrl.match(/\/api\/gifts\/(\d+)\/animated/);
  if (api) return `gift-tgs:${api[1]}`;
  return fetchUrl;
}

function decodeTgsJson(bytes: Uint8Array): object {
  // pako v3 `{ to: "string" }` can emit a broken string for TGS; decode bytes ourselves.
  const inflated = inflate(bytes);
  const jsonStr = new TextDecoder().decode(inflated);
  return JSON.parse(jsonStr) as object;
}

/** Sync peek of already-decoded Lottie JSON (avoids remount flash). */
export function peekCachedLottieData(url: string | null | undefined): object | null {
  const key = lottieCacheKey(url);
  if (!key) return null;
  return lottieResolved.get(key) ?? null;
}

export async function getCachedLottieData(url: string): Promise<object | null> {
  const key = lottieCacheKey(url);
  if (!key) return null;
  if (lottieGone.has(key)) return null;

  const resolved = lottieResolved.get(key);
  if (resolved) return resolved;

  const existing = lottieCache.get(key);
  if (existing) return existing;

  const fetchUrl = lottieFetchUrl(url) || ensureHttpsMediaUrl(url);
  if (!fetchUrl) return null;

  const promise = (async () => {
    try {
      const crossOrigin =
        typeof window !== "undefined" && fetchUrl.startsWith("http")
          ? !fetchUrl.startsWith(window.location.origin)
          : false;
      const res = await fetch(fetchUrl, {
        mode: crossOrigin ? "cors" : "same-origin",
        credentials: "omit",
        cache: "force-cache",
      });
      if (!res.ok) {
        if (res.status === 404 || res.status === 410) {
          lottieGone.add(key);
        }
        return null;
      }
      const bytes = new Uint8Array(await res.arrayBuffer());
      // Fragment gift animations are plain Lottie JSON (*.lottie.json).
      // Telegram gift stickers use gzipped TGS (magic 1f 8b).
      if (bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b) {
        return decodeTgsJson(bytes);
      }
      const text = new TextDecoder().decode(bytes).trim();
      if (text.startsWith("{") || text.startsWith("[")) {
        return JSON.parse(text) as object;
      }
      // Some proxies strip gzip headers — last resort inflate.
      return decodeTgsJson(bytes);
    } catch {
      // Allow a later retry (don't poison the cache with a permanent null).
      lottieCache.delete(key);
      return null;
    }
  })();

  lottieCache.set(key, promise);
  const result = await promise;
  if (result == null) {
    lottieCache.delete(key);
  } else {
    lottieResolved.set(key, result);
  }
  return result;
}
