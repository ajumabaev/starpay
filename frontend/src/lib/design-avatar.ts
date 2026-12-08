import { isDesignMode } from "@/lib/design-mode";
import { isTelegramUserpicCdnUrl, toAbsoluteAvatarUrl } from "@/lib/user-avatar-url";

/** Design-mode placeholder when API avatars are not served (img cannot use designMockFetch). */
export function designPlaceholderAvatarUrl(name: string): string {
  const label = encodeURIComponent((name || "User").trim().slice(0, 40) || "User");
  return `https://ui-avatars.com/api/?name=${label}&size=128&background=2a2a2c&color=a0a0a0&bold=true`;
}

export function resolveUserPhotoUrl(
  photoUrl: string | null | undefined,
  name?: string | null,
): string | null {
  const raw = (photoUrl || "").trim();
  if (!raw) return null;
  if (isTelegramUserpicCdnUrl(raw)) {
    return null;
  }
  if (isDesignMode() && raw.startsWith("/api/users/")) {
    return designPlaceholderAvatarUrl(name || "User");
  }
  return toAbsoluteAvatarUrl(raw) ?? raw;
}