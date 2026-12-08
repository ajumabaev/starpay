"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";
import { resolveUserPhotoUrl } from "@/lib/design-avatar";

interface UserAvatarProps {
  photoUrl?: string | null;
  /** Used when primary fails (e.g. stored avatar still syncing — TG userpic). */
  fallbackPhotoUrl?: string | null;
  className?: string;
  name?: string;
}

export function UserAvatar({ photoUrl, fallbackPhotoUrl, className, name }: UserAvatarProps) {
  const primary = resolveUserPhotoUrl(photoUrl, name);
  const fallbackRaw = resolveUserPhotoUrl(fallbackPhotoUrl, name);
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
        alt={name || "User"}
        className={cn("object-cover bg-[var(--avatar-bg)]", className)}
        decoding="async"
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