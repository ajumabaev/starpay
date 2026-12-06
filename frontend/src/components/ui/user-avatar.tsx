"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";

interface UserAvatarProps {
  photoUrl?: string | null;
  className?: string;
  name?: string;
}

export function UserAvatar({ photoUrl, className, name }: UserAvatarProps) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);

  useEffect(() => {
    setFailedUrl(null);
  }, [photoUrl]);

  if (photoUrl && failedUrl !== photoUrl) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={photoUrl}
        alt={name || "User"}
        className={cn("object-cover bg-[var(--avatar-bg)]", className)}
        onError={() => setFailedUrl(photoUrl)}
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
