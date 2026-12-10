import { ensureHttpsMediaUrl, getCachedLottieData } from "@/lib/gift-assets";
import { markMediaUrlReady } from "@/lib/media-ready";

const warmedImages = new Set<string>();
const warmedLottie = new Set<string>();

/** Push a raster URL into the browser HTTP/memory cache + session ready set. */
export function warmImageUrl(url: string | null | undefined): void {
  const safe = ensureHttpsMediaUrl(url);
  if (!safe || typeof window === "undefined") return;
  if (warmedImages.has(safe)) return;
  warmedImages.add(safe);
  const img = new Image();
  img.decoding = "async";
  img.onload = () => {
    const ready = () => markMediaUrlReady(safe);
    if (typeof img.decode === "function") {
      void img.decode().then(ready).catch(ready);
    } else {
      ready();
    }
  };
  img.src = safe;
}

/** Prefetch + decode Lottie/TGS via the shared module cache. */
export function warmLottieUrl(url: string | null | undefined): void {
  const safe = ensureHttpsMediaUrl(url);
  if (!safe || typeof window === "undefined") return;
  if (warmedLottie.has(safe)) return;
  warmedLottie.add(safe);
  void getCachedLottieData(safe).then((data) => {
    if (data == null) warmedLottie.delete(safe);
  });
}

/** Warm the first N image URLs from a catalog page (viewport-sized). */
export function warmImageUrls(
  urls: Array<string | null | undefined>,
  limit = 24,
): void {
  let n = 0;
  for (const url of urls) {
    if (n >= limit) break;
    const safe = ensureHttpsMediaUrl(url);
    if (!safe) continue;
    warmImageUrl(safe);
    n += 1;
  }
}
