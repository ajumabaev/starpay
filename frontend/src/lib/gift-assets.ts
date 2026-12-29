import { canonicalStoreMediaUrl, sameOriginCdnMediaUrl } from "@/lib/store-media-url";

const lottieCache = new Map<string, Promise<object | null>>();
const lottieResolved = new Map<string, object>();
/** Permanent upstream 404s — do not refetch this session. */
const lottieGone = new Set<string>();

const MAX_LOTTIE_FETCH_IN_FLIGHT = 3;
let lottieFetchInFlight = 0;
const lottieFetchWaiters: Array<() => void> = [];

async function withLottieFetchSlot<T>(fn: () => Promise<T>): Promise<T> {
  while (lottieFetchInFlight >= MAX_LOTTIE_FETCH_IN_FLIGHT) {
    await new Promise<void>((resolve) => {
      lottieFetchWaiters.push(resolve);
    });
  }
  lottieFetchInFlight += 1;
  try {
    return await fn();
  } finally {
    lottieFetchInFlight -= 1;
    const next = lottieFetchWaiters.shift();
    if (next) next();
  }
}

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
  if (canonical.startsWith("/")) {
    if (typeof window === "undefined") return canonical;
    return `${window.location.origin}${canonical}`;
  }
  return canonical;
}

const GIFT_TGS_ON_CDN = /\/gift_(\d+)\.tgs$/i;

function giftAnimatedApiUrl(giftId: string): string {
  if (typeof window === "undefined") return `/api/gifts/${giftId}/animated`;
  return `${window.location.origin}/api/gifts/${giftId}/animated`;
}

function isBrowserCrossOriginUrl(url: string): boolean {
  if (typeof window === "undefined" || !url.startsWith("http")) return false;
  try {
    return new URL(url).origin !== window.location.origin;
  } catch {
    return false;
  }
}

/** Ordered fetch targets: same-origin /cdn-media → same-origin API last (no cross-origin CDN fetch). */
export function lottieFetchCandidates(url: string | null | undefined): string[] {
  const safeUrl = ensureHttpsMediaUrl(url);
  if (!safeUrl) return [];

  const out: string[] = [];
  const sameOrigin = sameOriginCdnMediaUrl(safeUrl) ?? sameOriginCdnMediaUrl(url);
  if (sameOrigin) out.push(sameOrigin);

  if (
    safeUrl.startsWith("https://") &&
    !out.includes(safeUrl) &&
    !isBrowserCrossOriginUrl(safeUrl)
  ) {
    out.push(safeUrl);
  }

  try {
    const parsed = new URL(safeUrl);
    const match = parsed.pathname.match(GIFT_TGS_ON_CDN);
    if (match && typeof window !== "undefined") {
      const api = giftAnimatedApiUrl(match[1]);
      if (!out.includes(api)) out.push(api);
    }
  } catch {
    /* ignore */
  }

  if (safeUrl.startsWith("/") && typeof window !== "undefined") {
    const abs = `${window.location.origin}${safeUrl}`;
    if (!out.includes(abs)) out.push(abs);
  }

  return out;
}

/** @deprecated Use lottieFetchCandidates; kept for callers that need one URL. */
export function lottieFetchUrl(url: string | null | undefined): string | null {
  const candidates = lottieFetchCandidates(url);
  return candidates[0] ?? ensureHttpsMediaUrl(url);
}

/** One cache entry per gift whether the caller passed CDN or /api URL. */
function lottieCacheKey(url: string | null | undefined): string | null {
  const safe = ensureHttpsMediaUrl(url);
  if (!safe) return null;
  const match = safe.match(/gift_(\d+)\.tgs/i);
  if (match) return `gift-tgs:${match[1]}`;
  const api = safe.match(/\/api\/gifts\/(\d+)\/animated/);
  if (api) return `gift-tgs:${api[1]}`;
  return safe;
}

async function decodeTgsJson(bytes: Uint8Array): Promise<object> {
  const { inflate } = await import("pako");
  const inflated = inflate(bytes);
  const jsonStr = new TextDecoder().decode(inflated);
  return JSON.parse(jsonStr) as object;
}

async function fetchLottieBytes(
  url: string,
): Promise<{ bytes: Uint8Array } | { miss: "gone" } | { miss: "retry" }> {
  const crossOrigin =
    typeof window !== "undefined" && url.startsWith("http")
      ? !url.startsWith(window.location.origin)
      : false;
  const res = await fetch(url, {
    mode: crossOrigin ? "cors" : "same-origin",
    credentials: "omit",
    cache: "force-cache",
  });
  if (res.status === 404 || res.status === 410) return { miss: "gone" };
  if (!res.ok) return { miss: "retry" };
  return { bytes: new Uint8Array(await res.arrayBuffer()) };
}

async function decodeLottieBytes(bytes: Uint8Array): Promise<object | null> {
  if (bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b) {
    return decodeTgsJson(bytes);
  }
  const text = new TextDecoder().decode(bytes).trim();
  if (text.startsWith("{") || text.startsWith("[")) {
    return JSON.parse(text) as object;
  }
  return decodeTgsJson(bytes);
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

  const candidates = lottieFetchCandidates(url);
  if (!candidates.length) return null;

  const promise = withLottieFetchSlot(async () => {
    for (const fetchUrl of candidates) {
      try {
        const hit = await fetchLottieBytes(fetchUrl);
        if ("miss" in hit) {
          if (hit.miss === "gone") {
            lottieGone.add(key);
            return null;
          }
          continue;
        }
        return await decodeLottieBytes(hit.bytes);
      } catch {
        continue;
      }
    }
    return null;
  });

  lottieCache.set(key, promise);
  const result = await promise;
  if (result == null) {
    lottieCache.delete(key);
  } else {
    lottieResolved.set(key, result);
  }
  return result;
}