"use client";

import { Percent } from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { LocalizedLink } from "@/components/ui/localized-link";
import { cn } from "@/lib/cn";
import { useSubscriptionsMe } from "@/lib/hooks/use-subscriptions-me";
import { dictionaries } from "@/lib/i18n";

export function HomeDiscountCard() {
  const { locale, user } = useAuth();
  const t = dictionaries[locale];
  const { data: subMe } = useSubscriptionsMe(Boolean(user));

  if (subMe?.active) return null;

  return (
    <section className="rounded-[14px] bg-surface p-4" data-onboard="home-discount">
      <div className="flex items-center gap-3">
        <span
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
          aria-hidden
        >
          <Percent size={22} weight="bold" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-foreground">{t.homeDiscountTitle}</p>
          <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{t.homeDiscountHint}</p>
        </div>
        <LocalizedLink
          href="/subscriptions"
          prefetch
          className={cn(
            "inline-flex h-10 shrink-0 items-center justify-center rounded-full px-3",
            "bg-primary text-xs font-semibold text-primary-foreground",
            "transition hover:bg-primary-hover",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          )}
        >
          {t.homeDiscountPlansCta}
        </LocalizedLink>
      </div>
    </section>
  );
}
