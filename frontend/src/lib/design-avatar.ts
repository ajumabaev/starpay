import { isDesignMode } from "@/lib/design-mode";
import { canonicalStoreMediaUrl } from "@/lib/store-media-url";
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
  const canonical = canonicalStoreMediaUrl(raw) || raw;
  return toAbsoluteAvatarUrl(canonical) ?? canonical;
}

/** Leaderboard row: viewer uses /me CDN first; others use API row photo. */
export function resolveLeaderboardAvatarUrl(
  entryPhotoUrl: string | null | undefined,
  options: { isMe: boolean; meStoredAvatar: string | null | undefined },
): string | null {
  const me = resolveUserPhotoUrl(options.meStoredAvatar);
  const row = resolveUserPhotoUrl(entryPhotoUrl);
  if (options.isMe && me) return me;
  return row ?? (options.isMe ? me : null);
}

export function resolveLeaderboardAvatarFallback(
  entryPhotoUrl: string | null | undefined,
  options: { isMe: boolean; meStoredAvatar: string | null | undefined },
): string | null {
  if (!options.isMe) return null;
  const me = resolveUserPhotoUrl(options.meStoredAvatar);
  const row = resolveUserPhotoUrl(entryPhotoUrl);
  if (me && row && me !== row) return row;
  return null;
}