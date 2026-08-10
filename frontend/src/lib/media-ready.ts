import { ensureHttpsMediaUrl } from "@/lib/gift-assets";

/** Session URLs that already decoded successfully — skip fade / remount flash. */
const readyUrls = new Set<string>();

export function markMediaUrlReady(url: string | null | undefined): void {
  const safe = ensureHttpsMediaUrl(url);
  if (safe) readyUrls.add(safe);
}

export function isMediaUrlReady(url: string | null | undefined): boolean {
  const safe = ensureHttpsMediaUrl(url);
  return Boolean(safe && readyUrls.has(safe));
}
