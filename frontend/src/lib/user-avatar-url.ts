/** Resolve avatar URLs for <img> — absolute same-origin paths, https for TG/CDN. */

export function toAbsoluteAvatarUrl(url: string | null | undefined): string | null {
  const raw = (url || "").trim();
  if (!raw) return null;
  if (raw.startsWith("data:")) return raw;
  if (raw.startsWith("http://")) {
    return `https://${raw.slice("http://".length)}`;
  }
  if (raw.startsWith("https://")) return raw;
  if (typeof window !== "undefined" && raw.startsWith("/")) {
    return `${window.location.origin}${raw}`;
  }
  return raw;
}