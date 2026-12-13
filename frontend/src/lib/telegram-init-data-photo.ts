import { getTelegramWebApp } from "@/lib/telegram-webapp";
import {
  isTelegramUserpicCdnUrl,
  toAbsoluteAvatarUrl,
} from "@/lib/user-avatar-url";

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

/** Viewer Telegram userpic from Mini App initData (always allowed for self display). */
export function readTelegramInitDataPhotoUrl(options?: {
  /** Append ``_tg`` nonce on t.me userpic (default false). */
  bust?: boolean;
}): string | null {
  if (typeof window === "undefined") return null;
  const raw = getTelegramWebApp()?.initDataUnsafe?.user?.photo_url?.trim();
  if (!raw) return null;
  const normalized =
    raw.startsWith("//") ? toAbsoluteAvatarUrl(`https:${raw}`) : toAbsoluteAvatarUrl(raw);
  if (!normalized) return null;
  if (options?.bust) return bustTelegramUserpicDisplayUrl(normalized, Date.now());
  return normalized;
}