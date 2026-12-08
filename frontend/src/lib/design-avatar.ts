import { isDesignMode } from "@/lib/design-mode";
import { canonicalStoreMediaUrl } from "@/lib/store-media-url";
import { isTelegramUserpicCdnUrl, toAbsoluteAvatarUrl } from "@/lib/user-avatar-url";

/** For <img src>: allow viewer initData userpic; block t.me only when replacing stored API URLs. */
export function resolveAvatarImgUrl(
  photoUrl: string | null | undefined,
  name?: string | null,
): string | null {
  const raw = (photoUrl || "").trim();
  if (!raw) return null;
  if (isTelegramUserpicCdnUrl(raw)) {
    return toAbsoluteAvatarUrl(raw);
  }
  return resolveUserPhotoUrl(photoUrl, name);
}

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

/** Leaderboard row: viewer always uses initData; others use stored row photo from API. */
export function resolveLeaderboardAvatarUrl(
  entryPhotoUrl: string | null | undefined,
  options: {
    isMe: boolean;
    meStoredAvatar: string | null | undefined;
    meInitDataPhoto?: string | null | undefined;
  },
): string | null {
  if (options.isMe && options.meInitDataPhoto) {
    return options.meInitDataPhoto;
  }
  const row = resolveUserPhotoUrl(entryPhotoUrl);
  if (!options.isMe) return row;
  return resolveUserPhotoUrl(options.meStoredAvatar) ?? row;
}

export function resolveLeaderboardAvatarFallback(
  entryPhotoUrl: string | null | undefined,
  options: {
    isMe: boolean;
    meStoredAvatar: string | null | undefined;
    meInitDataPhoto?: string | null | undefined;
  },
): string | null {
  if (!options.isMe) return null;
  const stored = resolveUserPhotoUrl(options.meStoredAvatar);
  const row = resolveUserPhotoUrl(entryPhotoUrl);
  if (options.meInitDataPhoto && stored && stored !== options.meInitDataPhoto) {
    return stored;
  }
  if (options.meInitDataPhoto && row && row !== options.meInitDataPhoto) {
    return row;
  }
  if (stored && row && stored !== row) return row;
  return stored && !options.meInitDataPhoto ? stored : null;
}