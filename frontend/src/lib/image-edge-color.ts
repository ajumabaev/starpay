import { ensureHttpsMediaUrl } from "@/lib/gift-assets";

export const HERO_FALLBACK_BG = "#262520"; // --surface
const cache = new Map<string, string>();
/** Alias keys (NFT slug / gift id) → color, so detail can paint before URL is known. */
const keyCache = new Map<string, string>();

function clampByte(n: number): number {
  return Math.max(0, Math.min(255, Math.round(n)));
}

function rgbToCss(r: number, g: number, b: number): string {
  return `rgb(${clampByte(r)} ${clampByte(g)} ${clampByte(b)})`;
}

/** Quantize to reduce noise; Fragment backdrops are usually flat-ish. */
function bucketKey(r: number, g: number, b: number): number {
  const rq = r >> 3; // 0–31
  const gq = g >> 3;
  const bq = b >> 3;
  return (rq << 10) | (gq << 5) | bq;
}

function fromBucket(key: number): [number, number, number] {
  const rq = (key >> 10) & 31;
  const gq = (key >> 5) & 31;
  const bq = key & 31;
  // Center of bucket
  return [(rq << 3) + 4, (gq << 3) + 4, (bq << 3) + 4];
}

function remember(url: string, color: string, aliasKey?: string | null) {
  cache.set(url, color);
  const alias = (aliasKey || "").trim();
  if (alias) keyCache.set(alias, color);
}

/** Sync peek — used to paint hero bg before mounting media. */
export function peekCachedEdgeColor(url: string | null | undefined): string | null {
  const safe = ensureHttpsMediaUrl(url);
  if (!safe) return null;
  return cache.get(safe) ?? null;
}

/** Sync peek by NFT slug / gift id (set while warming list cards). */
export function peekCachedEdgeColorForKey(key: string | null | undefined): string | null {
  const k = (key || "").trim();
  if (!k) return null;
  return keyCache.get(k) ?? null;
}

export function rememberEdgeColorForKey(key: string | null | undefined, color: string): void {
  const k = (key || "").trim();
  if (!k || !color) return;
  keyCache.set(k, color);
}

/**
 * Dominant color from the outer border of an NFT preview (Fragment card backdrop).
 * Uses a mode over the edge band — mean of corners alone often picks anti-aliased junk.
 *
 * Prefer same-origin `/api/nfts/{slug}/preview-image` (Fragment CDN has no CORS).
 */
export async function extractImageEdgeColor(
  url: string | null | undefined,
  opts?: { key?: string | null },
): Promise<string> {
  const safe = ensureHttpsMediaUrl(url);
  if (!safe) return HERO_FALLBACK_BG;
  const hit = cache.get(safe);
  if (hit) {
    if (opts?.key) rememberEdgeColorForKey(opts.key, hit);
    return hit;
  }

  const color = await new Promise<string>((resolve) => {
    const img = new Image();
    if (!safe.startsWith("/") && typeof window !== "undefined" && !safe.startsWith(window.location.origin)) {
      img.crossOrigin = "anonymous";
    }
    img.decoding = "async";

    const fail = () => resolve(HERO_FALLBACK_BG);

    img.onerror = fail;
    img.onload = () => {
      try {
        const w = img.naturalWidth || img.width;
        const h = img.naturalHeight || img.height;
        if (w < 8 || h < 8) {
          fail();
          return;
        }
        const canvas = document.createElement("canvas");
        const size = 96;
        canvas.width = size;
        canvas.height = size;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        if (!ctx) {
          fail();
          return;
        }
        ctx.drawImage(img, 0, 0, size, size);
        const { data } = ctx.getImageData(0, 0, size, size);

        // Outer ~12% band — backdrop, not the collectible in the center.
        const band = Math.max(3, Math.floor(size * 0.12));
        const counts = new Map<number, number>();

        const push = (x: number, y: number) => {
          const i = (y * size + x) * 4;
          const a = data[i + 3] ?? 0;
          if (a < 220) return;
          const r = data[i] ?? 0;
          const g = data[i + 1] ?? 0;
          const b = data[i + 2] ?? 0;
          const key = bucketKey(r, g, b);
          counts.set(key, (counts.get(key) || 0) + 1);
        };

        for (let y = 0; y < size; y++) {
          for (let x = 0; x < size; x++) {
            const onEdge = x < band || y < band || x >= size - band || y >= size - band;
            if (onEdge) push(x, y);
          }
        }

        if (counts.size === 0) {
          fail();
          return;
        }

        let bestKey = 0;
        let bestCount = -1;
        for (const [key, count] of counts) {
          if (count > bestCount) {
            bestCount = count;
            bestKey = key;
          }
        }
        const [r, g, b] = fromBucket(bestKey);
        resolve(rgbToCss(r, g, b));
      } catch {
        fail();
      }
    };

    img.src = safe;
  });

  remember(safe, color, opts?.key);
  return color;
}
