"use client";

import { usePathname } from "next/navigation";
import {
  Broadcast,
  CaretRight,
  CurrencyDollar,
  Crown,
  Headset,
  Translate,
  UsersThree,
} from "@phosphor-icons/react";

import { useAuth } from "@/components/auth-provider";
import { LocalizedLink, useLocalizedRouter } from "@/components/ui/localized-link";
import { Skeleton } from "@/components/ui/skeleton";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { useAppCurrency } from "@/lib/hooks/use-app-currency";
import { useSubscriptionsMe } from "@/lib/hooks/use-subscriptions-me";
import { dictionaries } from "@/lib/i18n";
import { getLanguageLabel, stripLocale } from "@/lib/i18n/locale";
import { applyExternalLinks, normalizeExternalUrl } from "@/lib/navigation/external-links";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import { localizedPlanCopy } from "@/lib/subscriptions";
import { openTelegramContactLink } from "@/lib/telegram-channel";

type MenuItem = {
  id: string;
  label: string;
  href?: string;
  external?: boolean;
  trailing?: string;
  interactive?: boolean;
  onClick?: () => void;
};

function ProfileNavIcon({ id }: { id: string }) {
  const className = "h-[22px] w-[22px]";
  if (id === "referrals") return <UsersThree className={className} weight="regular" />;
  if (id === "language") return <Translate className={className} weight="regular" />;
  if (id === "currency") return <CurrencyDollar className={className} weight="regular" />;
  if (id === "support") return <Headset className={className} weight="regular" />;
  if (id === "subscribe" || id === "subscription") {
    return <Crown className={className} weight="regular" />;
  }
  return <Broadcast className={className} weight="regular" />;
}

function formatEndsAt(iso: string, locale: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(locale === "uz" ? "uz-UZ" : locale === "ru" ? "ru-RU" : "en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export function ProfileNavPanels() {
  const pathname = stripLocale(usePathname() || "/");
  const { locale, publicConfig } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];
  const { currencyId } = useAppCurrency();
  const { data: subMe, loading: subLoading } = useSubscriptionsMe();
  const paymentMethods = resolvePaymentMethods(publicConfig);

  const supportUrl = normalizeExternalUrl(publicConfig?.support_url);
  const communityUrl = normalizeExternalUrl(publicConfig?.community_url);

  const accountItems: MenuItem[] = [
    { id: "referrals", label: t.profileReferrals, href: "/referral" },
  ];

  const active = subMe?.active ?? null;
  const pending = subMe?.pending_order ?? null;
  const subPending = subLoading && !subMe;

  if (subPending) {
    // Avoid flashing "Subscribe" while /subscriptions/me is still loading.
  } else if (active) {
    const { title } = localizedPlanCopy(locale, active.plan);
    accountItems.unshift({
      id: "subscription",
      label: title,
      trailing: t.profileSubscriptionActive.replace(
        "{date}",
        formatEndsAt(active.ends_at, locale),
      ),
      interactive: false,
    });
  } else if (pending?.id) {
    accountItems.unshift({
      id: "subscribe",
      label: t.profileSubscribe,
      onClick: () => {
        const amount = pending.payment?.amount_to_pay || pending.amount_fiat || "";
        const currency = pending.payment?.fiat_currency || pending.fiat_currency || "UZS";
        void startPayFlow(
          {
            kind: "subscription",
            id: pending.id,
            amount: String(amount),
            currency: String(currency),
            payPath: `/subscriptions/orders/${pending.id}/pay`,
          },
          paymentMethods,
          (path) => router.push(path),
        ).catch((error) => showApiErrorToast(error, locale));
      },
    });
  } else {
    accountItems.unshift({
      id: "subscribe",
      label: t.profileSubscribe,
      href: "/subscriptions",
    });
  }

  const currencyTrailing = currencyId;

  const groups: { id: string; items: MenuItem[] }[] = [
    {
      id: "settings",
      items: [
        {
          id: "language",
          label: t.profileLanguage,
          href: "/profile/language",
          trailing: getLanguageLabel(locale),
        },
        {
          id: "currency",
          label: t.profileCurrency,
          href: "/profile/currency",
          trailing: currencyTrailing,
        },
      ],
    },
    {
      id: "account",
      items: accountItems,
    },
  ];

  const linkItems = applyExternalLinks<MenuItem>(
    [
      { id: "community", label: t.profileCommunity },
      { id: "support", label: t.profileSupport },
    ],
    {
      support: supportUrl,
      community: communityUrl,
    },
  );

  if (linkItems.length > 0) {
    groups.push({ id: "links", items: linkItems });
  }

  return (
    <div className="flex flex-col gap-2">
      {groups.map((group) => {
        if (group.items.length === 0 && !(group.id === "account" && subPending)) return null;

        return (
          <div
            key={group.id}
            className="divide-y divide-border-subtle overflow-hidden rounded-[16px] bg-surface"
          >
            {group.id === "account" && subPending ? (
              <div className="flex h-[72px] items-center gap-3 px-4">
                <Skeleton className="h-11 w-11 shrink-0 rounded-full" />
                <Skeleton className="h-4 w-28" />
                <Skeleton className="ml-auto h-4 w-20" />
              </div>
            ) : null}
            {group.items.map((item) => {
              const interactive =
                item.interactive !== false && Boolean(item.href || item.external || item.onClick);
              const className = cn(
                "flex h-[72px] w-full items-center gap-3 px-4 text-sm font-medium",
                interactive &&
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                interactive && pathname === item.href
                  ? "bg-nav-active text-foreground"
                  : interactive
                    ? "text-foreground hover:bg-surface-hover"
                    : "text-foreground",
              );

              const rowContent = (
                <>
                  <span
                    className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-surface-elevated text-primary"
                    aria-hidden
                  >
                    <ProfileNavIcon id={item.id} />
                  </span>
                  <span className="min-w-0 flex-1 truncate text-left">{item.label}</span>
                  {item.trailing ? (
                    <span className="shrink-0 text-sm text-muted-foreground">{item.trailing}</span>
                  ) : null}
                  {interactive ? (
                    <CaretRight
                      size={16}
                      weight="bold"
                      className="shrink-0 text-muted-foreground"
                      aria-hidden
                    />
                  ) : null}
                </>
              );

              if (item.onClick) {
                return (
                  <button key={item.id} type="button" className={className} onClick={item.onClick}>
                    {rowContent}
                  </button>
                );
              }

              if (item.external && item.href) {
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={className}
                    onClick={() => openTelegramContactLink(item.href!)}
                  >
                    {rowContent}
                  </button>
                );
              }

              if (!item.href || !interactive) {
                return (
                  <div key={item.id} className={className} aria-disabled={!interactive}>
                    {rowContent}
                  </div>
                );
              }

              return (
                <LocalizedLink
                  key={item.id}
                  href={item.href}
                  prefetch
                  className={className}
                  aria-current={pathname === item.href ? "page" : undefined}
                >
                  {rowContent}
                </LocalizedLink>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}
