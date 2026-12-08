"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";
import { resolveUserPhotoUrl } from "@/lib/design-avatar";

interface UserAvatarProps {
  photoUrl?: string | null;
  className?: string;
  name?: string;
}

export function UserAvatar({ photoUrl, className, name }: UserAvatarProps) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const src = resolveUserPhotoUrl(photoUrl, name);

  useEffect(() => {
    setFailedUrl(null);
  }, [src]);

  if (src && failedUrl !== src) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={src}
        alt={name || "User"}
        className={cn("object-cover bg-[var(--avatar-bg)]", className)}
        onError={() => setFailedUrl(src)}
      />
    );
  }

  // No photo (or it failed to load): Telegram-style initial on a colored circle.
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
