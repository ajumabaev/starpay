"use client";

import { Package } from "@phosphor-icons/react";
import { usePathname } from "next/navigation";
import { useCallback, useSyncExternalStore, type ReactNode } from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { LocalizedLink } from "@/components/ui/localized-link";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/cn";
import { isOrderScopedEvent, ORDERS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { isOrderAwaitingPayment, type Order } from "@/lib/orders";
import { copyWithFeedback } from "@/lib/copy";
import { useVirtualKeyboardOpen } from "@/lib/hooks/use-virtual-keyboard";
import { getActiveOverlayId, subscribeOverlay } from "@/lib/overlay-store";

const NAV = [
  {
    id: "home",
    href: "/",
    labelKey: "navHome" as const,
    match: (p: string) => p === "/",
    Icon: null as null,
    brand: true,
  },
  {
    id: "orders",
    href: "/orders",
    labelKey: "navOrders" as const,
    match: (p: string) => p.startsWith("/orders"),
    Icon: Package,
    brand: false,
  },
];

const SUCCESS_PATH = /^\/orders\/([^/]+)\/success\/?$/;
const PAY_PATH = /^\/orders\/([^/]+)\/pay\/?$/;

function useOverlayHidesNav() {
  return useSyncExternalStore(
    subscribeOverlay,
    () => getActiveOverlayId() != null,
    () => false,
  );
}

/** Hide floating nav under modals and while the soft keyboard is up. */
function useNavHidden() {
  const overlay = useOverlayHidesNav();
  const keyboard = useVirtualKeyboardOpen();
  return overlay || keyboard;
}

function NavCtaFrame({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  const hidden = useNavHidden();
  if (hidden) return null;
  return (
    <nav
      className={cn(
        "starpay-fixed-frame fixed z-40 shrink-0 overflow-hidden p-1",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
        "rounded-full border-t border-border-subtle bg-header shadow-[var(--nav-float-shadow)]",
      )}
      aria-label={label}
      style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
    >
      {children}
    </nav>
  );
}

function DefaultNav({ pathname }: { pathname: string }) {
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const hidden = useNavHidden();
  if (hidden) return null;

  return (
    <nav
      className={cn(
        "starpay-fixed-frame fixed z-40 shrink-0",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
        "rounded-full border-t border-border-subtle bg-header shadow-[var(--nav-float-shadow)]",
      )}
      aria-label="Mobile navigation"
      style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
    >
      <ul className="grid h-[var(--mobile-bottom-nav-height)] w-full grid-cols-2 gap-1 p-0.5">
        {NAV.map((item) => {
          const isActive = item.match(pathname);
          const itemClassName = cn(
            "flex h-full w-full flex-col items-center justify-center gap-0.5 rounded-full px-1",
            "transition-colors",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            isActive
              ? "bg-nav-active text-foreground"
              : "text-muted-foreground hover:bg-surface-hover/60 hover:text-foreground",
          );

          return (
            <li key={item.id} className="min-w-0">
              <LocalizedLink href={item.href} prefetch className={itemClassName} aria-current={isActive ? "page" : undefined}>
                {item.brand ? (
                  <StarPayLogo className="h-[22px] w-[22px]" />
                ) : item.Icon ? (
                  <item.Icon size={22} weight={isActive ? "fill" : "regular"} aria-hidden />
                ) : null}
                <span className="max-w-full truncate text-[0.625rem] font-medium leading-none">
                  {t[item.labelKey]}
                </span>
              </LocalizedLink>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

const ctaClassName = cn(
  "flex h-[var(--mobile-bottom-nav-height)] w-full items-center justify-center rounded-full",
  "bg-primary text-sm font-semibold text-primary-foreground",
  "transition hover:bg-primary-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
  "disabled:pointer-events-none disabled:opacity-60",
);

export function MobileBottomNav() {
  const pathname = stripLocale(usePathname());
  const { locale } = useAuth();
  const t = dictionaries[locale];
  const successMatch = pathname.match(SUCCESS_PATH);
  const successOrderId = successMatch?.[1];
  const payMatch = pathname.match(PAY_PATH);
  const payOrderId = payMatch?.[1];
  const checkoutOrderId = payOrderId || successOrderId || null;

  const checkoutFetcher = useCallback(() => {
    if (!checkoutOrderId) return Promise.reject(new Error("missing id"));
    return apiFetch<Order>(`/orders/${checkoutOrderId}`);
  }, [checkoutOrderId]);

  const { data: navOrder, reload: reloadNavOrder } = useCachedQuery<Order>(
    checkoutOrderId ? `orders:detail:${checkoutOrderId}` : null,
    checkoutFetcher,
    { staleMs: 30_000, enabled: !!checkoutOrderId },
  );

  useDomainEventReload(ORDERS_DOMAIN_EVENTS, reloadNavOrder, {
    scope: "orders",
    debounceMs: 180,
    invalidatePrefix: checkoutOrderId ? `orders:detail:${checkoutOrderId}` : "orders:",
    shouldHandle: (_event, data) => isOrderScopedEvent(checkoutOrderId ?? undefined, data),
    enabled: !!checkoutOrderId,
  });

  // Until checkout order is loaded, keep the CTA; hide only once we know it's paid/cancelled.
  const awaiting = !navOrder || isOrderAwaitingPayment(navOrder);

  // Pay / success CTAs only while the order still awaits payment.
  if (successOrderId && awaiting) {
    return (
      <NavCtaFrame label={t.payCta}>
        <LocalizedLink href={`/orders/${successOrderId}/pay`} prefetch className={ctaClassName}>
          {t.payCta}
        </LocalizedLink>
      </NavCtaFrame>
    );
  }

  if (payOrderId && awaiting) {
    const cardNumber = navOrder?.payment?.card?.number;

    const copyCard = () => {
      if (!cardNumber) return;
      copyWithFeedback(cardNumber.replace(/\s|-/g, ""), t.cardCopied, t.actionFailed);
    };

    return (
      <NavCtaFrame label={t.payCopyCard}>
        <button
          type="button"
          className={ctaClassName}
          disabled={!cardNumber}
          onClick={copyCard}
        >
          {t.payCopyCard}
        </button>
      </NavCtaFrame>
    );
  }

  return <DefaultNav pathname={pathname} />;
}
