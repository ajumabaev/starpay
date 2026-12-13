import { getTelegramWebApp } from "@/lib/telegram-webapp";
import {
  isTelegramUserpicCdnUrl,
  toAbsoluteAvatarUrl,
} from "@/lib/user-avatar-url";

const STORAGE_CANONICAL = "starpay:tg_userpic_canonical";
const STORAGE_NONCE = "starpay:tg_userpic_nonce";

/** Bypass WebView HTTP cache when Telegram keeps the same t.me/i/userpic URL for new SVG bytes. */
export function bustTelegramUserpicDisplayUrl(
  url: string | null | undefined,
  nonce: number | string = Date.now(),
): string | null {
  const abs = toAbsoluteAvatarUrl(url);
  if (!abs) return null;
  if (!isTelegramUserpicCdnUrl(abs)) return abs;
  if (/[?&]_tg=/i.test(abs)) {
    return abs.replace(/([?&])_tg=[^&]*/i, `$1_tg=${nonce}`);
  }
  const sep = abs.includes("?") ? "&" : "?";
  return `${abs}${sep}_tg=${nonce}`;
}

function readStoredNonce(canonical: string): string {
  if (typeof window === "undefined") return String(Date.now());
  try {
    const prev = sessionStorage.getItem(STORAGE_CANONICAL);
    let nonce = sessionStorage.getItem(STORAGE_NONCE);
    if (prev !== canonical || !nonce) {
      nonce = String(Date.now());
      sessionStorage.setItem(STORAGE_CANONICAL, canonical);
      sessionStorage.setItem(STORAGE_NONCE, nonce);
    }
    return nonce;
  } catch {
    return String(Date.now());
  }
}

/** Call when server/initData signals a new Telegram userpic URL (or forced refresh). */
export function bumpTelegramInitDataPhotoCache(canonical: string | null | undefined): void {
  if (typeof window === "undefined" || !canonical) return;
  try {
    sessionStorage.setItem(STORAGE_CANONICAL, canonical);
    sessionStorage.setItem(STORAGE_NONCE, String(Date.now()));
  } catch {
    /* private mode */
  }
}

/** Viewer Telegram userpic from Mini App initData (always allowed for self display). */
export function readTelegramInitDataPhotoUrl(options?: {
  /**
   * ``true`` — always new ``_tg`` nonce (visibility / stale SVG).
   * ``false`` — raw CDN URL without bust.
   * default — stable ``_tg`` per canonical URL across reloads; new nonce when URL changes.
   */
  bust?: boolean;
}): string | null {
  if (typeof window === "undefined") return null;
  const raw = getTelegramWebApp()?.initDataUnsafe?.user?.photo_url?.trim();
  if (!raw) return null;
  const normalized =
    raw.startsWith("//") ? toAbsoluteAvatarUrl(`https:${raw}`) : toAbsoluteAvatarUrl(raw);
  if (!normalized) return null;

  if (options?.bust === false) return normalized;
  if (options?.bust === true) return bustTelegramUserpicDisplayUrl(normalized, Date.now());

  if (!isTelegramUserpicCdnUrl(normalized)) return normalized;
  const nonce = readStoredNonce(normalized);
  return bustTelegramUserpicDisplayUrl(normalized, nonce);
}