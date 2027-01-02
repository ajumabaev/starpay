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

/** Build-time env can be empty; infer public CDN host from the site hostname in the browser. */
export function effectiveMediaCdnHost(): string {
  if (MEDIA_CDN_HOST) return MEDIA_CDN_HOST;
  if (typeof window !== "undefined") {
    const site = window.location.hostname.toLowerCase();
    if (site === "starpay.com.uz" || site === "www.starpay.com.uz") return "media.starpay.com.uz";
    if (site === "market.jumabaev.com") return "media.starpay.com.uz";
    if (site.startsWith("market.") && site.includes(".")) {
      return `media.${site.slice(site.indexOf(".") + 1)}`;
    }
  }
  if (SITE_HOST === "starpay.com.uz" || SITE_HOST === "www.starpay.com.uz" || SITE_HOST === "market.jumabaev.com") {
    return "media.starpay.com.uz";
  }
  return "";
}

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
  const cdnHost = effectiveMediaCdnHost();
  if (!trimmed || !cdnHost) return trimmed;
  try {
    const url = new URL(trimmed);
    const host = url.hostname.toLowerCase();
    if (host === cdnHost) return trimmed;
    const siteHost =
      SITE_HOST ||
      (typeof window !== "undefined" ? window.location.hostname.toLowerCase() : "");
    if (siteHost && host === siteHost) {
      const key = mediaObjectKey(trimmed);
      if (key) {
        const [objectPath, query = ""] = key.includes("?") ? key.split("?", 2) : [key, ""];
        return `https://${cdnHost}/${objectPath.replace(/^\/+/, "")}${query ? `?${query}` : ""}`;
      }
    }
  } catch {
    /* not absolute */
  }
  const key = mediaObjectKey(trimmed);
  if (!key) return trimmed;
  const [objectPath, query = ""] = key.includes("?") ? key.split("?", 2) : [key, ""];
  return `https://${cdnHost}/${objectPath.replace(/^\/+/, "")}${query ? `?${query}` : ""}`;
}

/** Same-origin path proxied to R2 (Caddy / Next) — fetch()-safe without CORS. */
export function sameOriginCdnMediaUrl(src: string | null | undefined): string | null {
  if (typeof window === "undefined") return null;
  const raw = (src || "").trim();
  if (!raw) return null;
  const origin = window.location.origin;
  if (raw.startsWith(`${origin}/cdn-media/`)) return raw;
  if (raw.startsWith("/cdn-media/")) return `${origin}${raw}`;

  const cdnHost = effectiveMediaCdnHost();
  for (const candidate of [raw, canonicalStoreMediaUrl(raw)]) {
    const key = mediaObjectKey(candidate);
    if (!key) continue;
    if (cdnHost) {
      try {
        const parsed = new URL(
          candidate.startsWith("http") ? candidate : `https://${cdnHost}/${key}`,
        );
        if (parsed.hostname.toLowerCase() !== cdnHost) continue;
      } catch {
        continue;
      }
    }
    const [objectPath, query = ""] = key.includes("?") ? key.split("?", 2) : [key, ""];
    const path = objectPath.replace(/^\/+/, "");
    if (!path) continue;
    return `${origin}/cdn-media/${path}${query ? `?${query}` : ""}`;
  }
  return null;
}