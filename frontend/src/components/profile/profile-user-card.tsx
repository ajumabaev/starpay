"use client";

import { useAuth } from "@/components/auth-provider";
import { UserAvatar } from "@/components/ui/user-avatar";
import { cn } from "@/lib/cn";

function resolveDisplayName(user: {
  telegram_first_name?: string;
  telegram_username?: string;
} | null): { name: string; username: string } {
  const fromMe = (user?.telegram_first_name || "").trim();
  const username = (user?.telegram_username || "").trim();
  if (fromMe) return { name: fromMe, username };
  if (typeof window !== "undefined") {
    const tg = window.Telegram?.WebApp?.initDataUnsafe?.user;
    const first = (tg?.first_name || "").trim();
    const tgUser = (tg?.username || "").trim();
    if (first) return { name: first, username: username || tgUser };
  }
  return { name: username || "User", username };
}

export function ProfileUserCard({ className }: { className?: string }) {
  const { user, photoUrl, photoThumbUrl, initDataPhotoUrl, telegramPhotoUrl } = useAuth();
  const initDataPrimary = Boolean(initDataPhotoUrl);
  const primaryPhoto = initDataPhotoUrl ?? photoThumbUrl ?? photoUrl;
  const fallbackPhoto = initDataPrimary
    ? null
    : telegramPhotoUrl ?? photoThumbUrl ?? photoUrl;
  const { name, username } = resolveDisplayName(user);

  return (
    <div className={cn("flex flex-col items-center gap-3 p-5", className)} data-onboard="profile-card">
      <div className="h-[76px] w-[76px] shrink-0 overflow-hidden rounded-full">
        <UserAvatar
          photoUrl={primaryPhoto}
          photoThumbUrl={initDataPrimary ? null : photoThumbUrl}
          fallbackPhotoUrl={fallbackPhoto}
          initDataPrimary={initDataPrimary}
          name={name}
          className="h-full w-full"
          sizes="76px"
        />
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-lg font-semibold text-foreground">{name}</p>
      </div>
    </div>
  );
}
