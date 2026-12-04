"use client";

import { useEffect, useState } from "react";

import { cn } from "@/lib/cn";

interface UserAvatarProps {
  photoUrl?: string | null;
  className?: string;
  name?: string;
}

/** Telegram-style default avatar for accounts with no profile photo. */
function DefaultTelegramAvatar({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 100 100"
      className={cn("block", className)}
      role="img"
      aria-label="Telegram default avatar"
    >
      <circle cx="50" cy="50" r="50" fill="#2b2f36" />
      <path
        fill="#5b636e"
        d="M50 29a13 13 0 1 1 0 26 13 13 0 0 1 0-26zm0 32c-11.5 0-22 6.5-22 13.5v1.5h44v-1.5C72 67.5 61.5 61 50 61z"
      />
    </svg>
  );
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
        className={cn("object-cover", className)}
        style={{ background: "var(--avatar-bg)" }}
        onError={() => setFailedUrl(photoUrl)}
      />
    );
  }

  // No photo (or the proxy 404s): show the Telegram default silhouette.
  return <DefaultTelegramAvatar className={className} />;
}
