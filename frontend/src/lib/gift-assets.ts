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

function decodeTgsJson(bytes: Uint8Array): object {
  // pako v3 `{ to: "string" }` can emit a broken string for TGS; decode bytes ourselves.
  const inflated = inflate(bytes);
  const jsonStr = new TextDecoder().decode(inflated);
  return JSON.parse(jsonStr) as object;
}

/** Sync peek of already-decoded Lottie JSON (avoids remount flash). */
export function peekCachedLottieData(url: string | null | undefined): object | null {
  const safeUrl = ensureHttpsMediaUrl(url);
  if (!safeUrl) return null;
  return lottieResolved.get(safeUrl) ?? null;
}

export async function getCachedLottieData(url: string): Promise<object | null> {
  const safeUrl = ensureHttpsMediaUrl(url);
  if (!safeUrl) return null;
  if (lottieGone.has(safeUrl)) return null;

  const resolved = lottieResolved.get(safeUrl);
  if (resolved) return resolved;

  const existing = lottieCache.get(safeUrl);
  if (existing) return existing;

  const promise = (async () => {
    try {
      const res = await fetch(safeUrl, {
        mode: "cors",
        credentials: "omit",
        cache: "force-cache",
      });
      if (!res.ok) {
        if (res.status === 404 || res.status === 410) {
          lottieGone.add(safeUrl);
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
      lottieCache.delete(safeUrl);
      return null;
    }
  })();

  lottieCache.set(safeUrl, promise);
  const result = await promise;
  if (result == null) {
    lottieCache.delete(safeUrl);
  } else {
    lottieResolved.set(safeUrl, result);
  }
  return result;
}
