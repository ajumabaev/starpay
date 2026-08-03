import { cn } from "@/lib/cn";

interface UserAvatarProps {
  photoUrl?: string | null;
  className?: string;
  name?: string;
}

export function UserAvatar({ photoUrl, className, name }: UserAvatarProps) {
  if (photoUrl) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={photoUrl}
        alt={name || "User"}
        className={cn("object-cover", className)}
        style={{ background: "var(--avatar-bg)" }}
      />
    );
  }

  const initial = (name || "U").trim().charAt(0).toUpperCase();

  return (
    <div
      className={cn("flex items-center justify-center text-sm font-semibold text-[var(--avatar-figure)]", className)}
      style={{ background: "var(--avatar-bg)" }}
      aria-hidden={!name}
    >
      {initial}
    </div>
  );
}
