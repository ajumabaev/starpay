/**
 * Library / R2 CDN URLs — rewrite same-origin `/media/library/…` to the public CDN host.
 */

export const MEDIA_CDN_HOST = (process.env.NEXT_PUBLIC_MEDIA_CDN_HOST || "")
  .trim()
  .replace(/^https?:\/\//, "")
  .split("/")[0]
  .toLowerCase();

const SITE_HOST = (process.env.NEXT_PUBLIC_SITE_URL || "")
  .trim()
  .replace(/^https?:\/\//, "")
  .split("/")[0]
  .toLowerCase();

/** `library/…` or `users/avatars/…` key from `/media/…`, CDN URL, or bare path. */
export function mediaObjectKey(src: string): string | null {
  const raw = (src || "").trim();
  if (!raw) return null;
  let path = raw.split("?")[0] || raw;
  let search = "";
  const q = raw.indexOf("?");
  if (q >= 0) search = raw.slice(q);
  try {
    if (path.startsWith("http://") || path.startsWith("https://")) {
      const url = new URL(raw);
      path = url.pathname;
      search = url.search;
    }
  } catch {
    /* keep path */
  }
  if (path.startsWith("/media/")) path = path.slice("/media/".length);
  else if (path.startsWith("/")) path = path.slice(1);
  // Public bucket keys (library frames, avatars, gift revisions, …).
  if (
    !path.startsWith("library/") &&
    !path.startsWith("users/") &&
    !path.startsWith("gifts/")
  ) {
    return null;
  }
  return search ? `${path}${search}` : path;
}

export function canonicalStoreMediaUrl(src: string | null | undefined): string {
  const trimmed = (src || "").trim();
  if (!trimmed || !MEDIA_CDN_HOST) return trimmed;
  try {
    const url = new URL(trimmed);
    const host = url.hostname.toLowerCase();
    if (host === MEDIA_CDN_HOST) return trimmed;
    if (SITE_HOST && host === SITE_HOST) {
      const key = mediaObjectKey(trimmed);
      if (key) {
        const [objectPath, query = ""] = key.includes("?") ? key.split("?", 2) : [key, ""];
        return `https://${MEDIA_CDN_HOST}/${objectPath.replace(/^\/+/, "")}${query ? `?${query}` : ""}`;
      }
    }
  } catch {
    /* not absolute */
  }
  const key = mediaObjectKey(trimmed);
  if (!key) return trimmed;
  const [objectPath, query = ""] = key.includes("?") ? key.split("?", 2) : [key, ""];
  return `https://${MEDIA_CDN_HOST}/${objectPath.replace(/^\/+/, "")}${query ? `?${query}` : ""}`;
}

/** Same-origin path proxied to R2 (Caddy / Next) — fetch()-safe without CORS. */
export function sameOriginCdnMediaUrl(src: string | null | undefined): string | null {
  if (!MEDIA_CDN_HOST || typeof window === "undefined") return null;
  const canonical = canonicalStoreMediaUrl(src);
  if (!canonical) return null;
  try {
    const url = new URL(canonical);
    if (url.hostname.toLowerCase() !== MEDIA_CDN_HOST) return null;
    const objectPath = url.pathname.replace(/^\/+/, "");
    if (!objectPath) return null;
    return `${window.location.origin}/cdn-media/${objectPath}${url.search}`;
  } catch {
    return null;
  }
}