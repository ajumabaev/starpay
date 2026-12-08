/** When CDN avatar 404s during sync, retry same-origin API proxy. */

const CDN_AVATAR = /\/users\/avatars\/u(\d+)(?:_thumb)?\.[a-z0-9]+/i;

export function apiAvatarFallbackFromCdnUrl(url: string | null | undefined): string | null {
  const raw = (url || "").trim();
  if (!raw || typeof window === "undefined") return null;
  const match = raw.match(CDN_AVATAR);
  if (!match) return null;
  const q = raw.includes("?") ? raw.slice(raw.indexOf("?")) : "";
  const userId = match[1];
  const isThumb = /_thumb\./i.test(raw);
  const path = isThumb ? `/api/users/${userId}/avatar/thumb` : `/api/users/${userId}/avatar`;
  return `${window.location.origin}${path}${q}`;
}

export function avatarUrlsShareOrigin(a: string | null, b: string | null): boolean {
  if (!a || !b) return false;
  if (!a.startsWith("http") || !b.startsWith("http")) {
    return a.startsWith("/") && b.startsWith("/");
  }
  try {
    return new URL(a).origin === new URL(b).origin;
  } catch {
    return false;
  }
}