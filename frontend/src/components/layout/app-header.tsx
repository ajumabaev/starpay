"use client";

import { usePathname } from "next/navigation";

import { useAuth } from "@/components/auth-provider";
import { StarsMark } from "@/components/icons/stars-mark";
import { LocalizedLink } from "@/components/ui/localized-link";
import { UserAvatar } from "@/components/ui/user-avatar";
import { cn } from "@/lib/cn";
import { formatCrypto } from "@/lib/format";
import { dictionaries } from "@/lib/i18n";
import { useRewardsBalance } from "@/lib/hooks/use-rewards-balance";
import { useHeaderTitleOverride } from "@/lib/hooks/use-page-header-title";
import { resolveAppHeaderTitle } from "@/lib/route-titles";

function displayNameFromAuth(user: {
  telegram_first_name?: string;
  telegram_username?: string;
} | null): string {
  const fromMe = (user?.telegram_first_name || "").trim();
  if (fromMe) return fromMe;
  if (typeof window !== "undefined") {
    const tg = window.Telegram?.WebApp?.initDataUnsafe?.user;
    const first = (tg?.first_name || "").trim();
    if (first) return first;
  }
  const uname = (user?.telegram_username || "").trim();
  return uname || "User";
}

export function AppHeader() {
  const pathname = usePathname() || "/";
  const { user, locale, photoUrl } = useAuth();
  const t = dictionaries[locale];
  const routeTitle = resolveAppHeaderTitle(pathname, t);
  const titleOverride = useHeaderTitleOverride();
  const title = titleOverride || routeTitle;
  const { data: rewards } = useRewardsBalance(Boolean(user));
  const available = rewards?.available ?? user?.reward_stars ?? "0";
  const name = displayNameFromAuth(user);

  return (
    <header
      className={cn(
        "starpay-fixed-frame starpay-header-scroll-bg fixed top-0 z-40 flex w-full shrink-0 flex-col",
      )}
    >
      <div
        className={cn(
          "relative flex h-[var(--header-height)] w-full items-center justify-between gap-2 px-[var(--space-page-x)]",
        )}
      >
        <LocalizedLink
          href="/profile"
          prefetch
          className={cn(
            "flex h-[var(--header-control-size)] w-[var(--header-control-size)] shrink-0",
            "items-center justify-center overflow-hidden rounded-full",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
          aria-label={t.profileTitle}
        >
          <UserAvatar photoUrl={photoUrl} name={name} className="h-full w-full rounded-full" />
        </LocalizedLink>

        <h1 className="pointer-events-none absolute left-1/2 max-w-[45vw] -translate-x-1/2 truncate text-center text-base font-semibold tracking-tight text-foreground">
          {title}
        </h1>

        <LocalizedLink
          href="/rewards/withdraw"
          prefetch
          className={cn(
            "flex h-[var(--header-control-size)] min-w-[4.5rem] max-w-[9.5rem] shrink-0",
            "items-center justify-center overflow-hidden rounded-full bg-balance",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
          aria-label={t.withdrawTitle}
        >
          <span className="flex min-w-0 items-center gap-1.5 px-3 text-[13px] font-semibold leading-none text-foreground">
            <span className="truncate tabular-nums">{formatCrypto(available)}</span>
            <StarsMark className="h-4 w-4 shrink-0" />
          </span>
        </LocalizedLink>
      </div>
    </header>
  );
}
