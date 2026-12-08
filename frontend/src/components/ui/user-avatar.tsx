"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";
import { resolveUserPhotoUrl } from "@/lib/design-avatar";

interface UserAvatarProps {
  photoUrl?: string | null;
  /** 128px WebP when API provides thumb + preview (like gift catalog srcSet). */
  photoThumbUrl?: string | null;
  /** Used when primary fails (e.g. stored avatar still syncing — TG userpic). */
  fallbackPhotoUrl?: string | null;
  className?: string;
  name?: string;
  sizes?: string;
}

export function UserAvatar({
  photoUrl,
  photoThumbUrl,
  fallbackPhotoUrl,
  className,
  name,
  sizes = "80px",
}: UserAvatarProps) {
  const primary = resolveUserPhotoUrl(photoUrl, name);
  const thumb = resolveUserPhotoUrl(photoThumbUrl, name);
  const fallbackRaw = resolveUserPhotoUrl(fallbackPhotoUrl, name);
  const srcSet =
    thumb && primary && thumb !== primary ? `${thumb} 128w, ${primary} 256w` : undefined;
  const fallback =
    fallbackRaw && primary && fallbackRaw === primary ? null : fallbackRaw;
  const [primaryFailed, setPrimaryFailed] = useState(false);
  const [fallbackFailed, setFallbackFailed] = useState(false);

  useEffect(() => {
    setPrimaryFailed(false);
    setFallbackFailed(false);
  }, [primary, fallbackRaw]);

  const src =
    primary && !primaryFailed
      ? primary
      : fallback && !fallbackFailed
        ? fallback
        : null;

  if (src) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        key={src}
        src={src}
        srcSet={src === primary ? srcSet : undefined}
        sizes={src === primary && srcSet ? sizes : undefined}
        alt={name || "User"}
        className={cn("object-cover bg-[var(--avatar-bg)]", className)}
        decoding="async"
        loading="lazy"
        onError={() => {
          if (primary && src === primary) {
            setPrimaryFailed(true);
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