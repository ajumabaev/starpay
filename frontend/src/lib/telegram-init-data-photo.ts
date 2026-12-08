import { getTelegramWebApp } from "@/lib/telegram-webapp";
import { toAbsoluteAvatarUrl } from "@/lib/user-avatar-url";

/** Viewer Telegram userpic from Mini App initData (always allowed for self display). */
export function readTelegramInitDataPhotoUrl(): string | null {
  if (typeof window === "undefined") return null;
  const raw = getTelegramWebApp()?.initDataUnsafe?.user?.photo_url?.trim();
  if (!raw) return null;
  if (raw.startsWith("//")) return toAbsoluteAvatarUrl(`https:${raw}`);
  return toAbsoluteAvatarUrl(raw);
}