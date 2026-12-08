/** Resolve avatar URLs for <img> — absolute same-origin paths, https for TG/CDN. */

/** Telegram Mini App often ships t.me/i/userpic/….svg — we serve copies from R2/API instead. */
export function isTelegramUserpicCdnUrl(url: string | null | undefined): boolean {
  const raw = (url || "").trim().toLowerCase();
  if (!raw) return false;
  return raw.includes("t.me/i/userpic") || raw.includes("telegram.org/i/userpic");
}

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