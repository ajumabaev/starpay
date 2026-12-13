"use client";

import { useEffect, useState } from "react";

import {
  apiAvatarFallbackFromCdnUrl,
  avatarUrlsShareOrigin,
} from "@/lib/avatar-fallback-url";
import { cn } from "@/lib/cn";
import { resolveAvatarImgUrl } from "@/lib/design-avatar";
import { bustTelegramUserpicDisplayUrl } from "@/lib/telegram-init-data-photo";
import { isTelegramUserpicCdnUrl } from "@/lib/user-avatar-url";

interface UserAvatarProps {
  photoUrl?: string | null;
  /** 128px WebP when API provides thumb + preview (like gift catalog srcSet). */
  photoThumbUrl?: string | null;
  /** Used when primary fails (e.g. stored avatar still syncing — TG userpic). */
  fallbackPhotoUrl?: string | null;
  /**
   * Mini App viewer: initData is authoritative — retry primary once, then letter initial;
   * never fall back to R2/API copy.
   */
  initDataPrimary?: boolean;
  className?: string;
  name?: string;
  sizes?: string;
}

function withRetryQuery(url: string, retry: number): string {
  if (retry <= 0) return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}_rv=${retry}`;
}

export function UserAvatar({
  photoUrl,
  photoThumbUrl,
  fallbackPhotoUrl,
  initDataPrimary = false,
  className,
  name,
  sizes = "80px",
}: UserAvatarProps) {
  let primary = resolveAvatarImgUrl(photoUrl, name);
  if (
    initDataPrimary &&
    primary &&
    isTelegramUserpicCdnUrl(primary) &&
    !/[?&]_tg=/i.test(primary)
  ) {
    primary = bustTelegramUserpicDisplayUrl(primary, Date.now());
  }
  const thumb = resolveAvatarImgUrl(photoThumbUrl, name);
  const fallbackRaw = initDataPrimary
    ? null
    : resolveAvatarImgUrl(fallbackPhotoUrl, name);
  const canSrcSet =
    thumb && primary && thumb !== primary && avatarUrlsShareOrigin(thumb, primary);
  const srcSet = canSrcSet ? `${thumb} 128w, ${primary} 256w` : undefined;
  const fallback =
    fallbackRaw && primary && fallbackRaw === primary ? null : fallbackRaw;
  const cdnApiFallback = primary ? apiAvatarFallbackFromCdnUrl(primary) : null;
  const [noSrcSet, setNoSrcSet] = useState(false);
  const [primaryFailed, setPrimaryFailed] = useState(false);
  const [cdnRetryFailed, setCdnRetryFailed] = useState(false);
  const [fallbackFailed, setFallbackFailed] = useState(false);
  const [primaryRetry, setPrimaryRetry] = useState(0);

  useEffect(() => {
    setNoSrcSet(false);
    setPrimaryFailed(false);
    setCdnRetryFailed(false);
    setFallbackFailed(false);
    setPrimaryRetry(0);
  }, [primary, thumb, fallbackRaw]);

  const primarySrc = primary ? withRetryQuery(primary, primaryRetry) : null;
  const tryCdnApi =
    !initDataPrimary &&
    cdnApiFallback &&
    primaryFailed &&
    !cdnRetryFailed &&
    cdnApiFallback !== primary;
  const src = tryCdnApi
    ? cdnApiFallback
    : primarySrc && !primaryFailed
      ? primarySrc
      : !initDataPrimary && fallback && !fallbackFailed
        ? fallback
        : null;

  if (src) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        key={src}
        src={src}
        srcSet={src === primarySrc && srcSet && !noSrcSet ? srcSet : undefined}
        sizes={src === primarySrc && srcSet && !noSrcSet ? sizes : undefined}
        alt={name || "User"}
        className={cn("object-cover bg-[var(--avatar-bg)]", className)}
        decoding="async"
        loading={initDataPrimary ? "eager" : "lazy"}
        fetchPriority={initDataPrimary ? "high" : undefined}
        onError={() => {
          if (primarySrc && (src === primarySrc || src === primary)) {
            if (srcSet && !noSrcSet && !initDataPrimary) {
              setNoSrcSet(true);
              return;
            }
            if (initDataPrimary && primaryRetry < 1) {
              setPrimaryRetry(1);
              return;
            }
            setPrimaryFailed(true);
            return;
          }
          if (cdnApiFallback && src === cdnApiFallback) {
            setCdnRetryFailed(true);
            return;
          }
          if (fallback && src === fallback) {
            setFallbackFailed(true);
          }
        }}
      />
    );
  }

  const initial = (name || "U").trim().charAt(0).toUpperCase();

  return (
    <div
      className={cn(
        "flex items-center justify-center bg-[var(--avatar-bg)] text-sm font-semibold text-[var(--avatar-figure)]",
        className,
      )}
      aria-hidden={!name}
    >
      {initial}
    </div>
  );
}