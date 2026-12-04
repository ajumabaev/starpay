"use client";

import { Coins, CopySimple, Gift, Package } from "@phosphor-icons/react";
import { usePathname } from "next/navigation";
import { useCallback, useSyncExternalStore, type ReactNode } from "react";

import { StarPayLogo } from "@/components/icons/starpay-logo";
import { LocalizedLink, useLocalizedRouter } from "@/components/ui/localized-link";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/components/auth-provider";
import { useTelegramSignIn } from "@/components/auth/telegram-sign-in-provider";
import { isShopProtectedPath } from "@/lib/shop-protected-paths";
import { isTelegramMiniApp } from "@/lib/telegram-webapp";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { isOrderScopedEvent, ORDERS_DOMAIN_EVENTS, SUBSCRIPTIONS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { isOrderAwaitingPayment, type Order } from "@/lib/orders";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import {
  isSubscriptionAwaitingPayment,
  isSubscriptionScopedEvent,
  type SubscriptionOrder,
} from "@/lib/subscriptions";
import { copyWithFeedback } from "@/lib/copy";
import { useBottomCtaState } from "@/lib/hooks/use-bottom-cta";
import { useVirtualKeyboardOpen } from "@/lib/hooks/use-virtual-keyboard";
import { getActiveOverlayHidesNav, subscribeOverlay } from "@/lib/overlay-store";
import { warmRouteData } from "@/lib/warm-app-data";

const ORDERS_LIST_PATHS = new Set(["/orders", "/orders/all", "/orders/completed", "/orders/cancelled"]);

const NAV = [
  {
    id: "home",
    href: "/shop",
    labelKey: "navHome" as const,
    match: (p: string) => p === "/shop",
    Icon: null as null,
    brand: true,
  },
  {
    id: "gifts",
    href: "/gifts",
    labelKey: "navGifts" as const,
    // Gifts bottom tab covers Telegram gifts + NFT catalog (header tabs switch).
    match: (p: string) =>
      p === "/gifts" ||
      p.startsWith("/gifts/") ||
      p === "/nfts" ||
      p.startsWith("/nfts/"),
    Icon: Gift,
    brand: false,
  },
  {
    id: "orders",
    href: "/orders/all",
    labelKey: "navOrders" as const,
    match: (p: string) => ORDERS_LIST_PATHS.has(p),
    Icon: Package,
    brand: false,
  },
  {
    id: "tasks",
    href: "/tasks/special",
    labelKey: "navTasks" as const,
    match: (p: string) => p === "/tasks" || p.startsWith("/tasks/"),
    Icon: Coins,
    brand: false,
  },
];

/** Default home/gifts(+nfts)/orders/tasks chrome — nowhere else. */
function isDefaultNavPath(pathname: string): boolean {
  return (
    pathname === "/shop" ||
    pathname === "/gifts" ||
    pathname.startsWith("/gifts/") ||
    pathname === "/nfts" ||
    pathname.startsWith("/nfts/") ||
    ORDERS_LIST_PATHS.has(pathname) ||
    pathname === "/tasks" ||
    pathname.startsWith("/tasks/")
  );
}

const SUCCESS_PATH = /^\/orders\/([^/]+)\/success\/?$/;
const PAY_PATH = /^\/orders\/([^/]+)\/pay\/?$/;
const SUB_PAY_PATH = /^\/subscriptions\/orders\/([^/]+)\/pay\/?$/;

function useOverlayHidesNav() {
  return useSyncExternalStore(
    subscribeOverlay,
    () => getActiveOverlayHidesNav(),
    () => false,
  );
}

/** Hide floating nav under modals and while the soft keyboard is up. */
function useNavHidden() {
  const overlay = useOverlayHidesNav();
  const keyboard = useVirtualKeyboardOpen();
  if (overlay) return true;
  return keyboard;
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
        "starpay-fixed-frame fixed z-40 shrink-0",
        "starpay-keyboard-hide",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
      )}
      aria-label={label}
    >
      {children}
    </nav>
  );
}

function DefaultNav({ pathname }: { pathname: string }) {
  const { locale, user, sessionRestorePending } = useAuth();
  const { openSignIn } = useTelegramSignIn();
  const t = dictionaries[locale];
  const hidden = useNavHidden();
  if (hidden) return null;

  const onNavClick = (href: string, event: { preventDefault: () => void }) => {
    if (user || isTelegramMiniApp() || sessionRestorePending) return;
    if (!isShopProtectedPath(href)) return;
    event.preventDefault();
    openSignIn({ blocking: true });
  };

  return (
    <nav
      data-onboard="nav-bar"
      className={cn(
        "starpay-fixed-frame starpay-keyboard-hide fixed z-40 shrink-0",
        "bottom-[var(--mobile-bottom-nav-offset)] left-[calc(2*var(--space-page-x))] right-[calc(2*var(--space-page-x))]",
        "rounded-full border-t border-border-subtle bg-header shadow-[var(--nav-float-shadow)]",
      )}
      aria-label="Mobile navigation"
      style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
    >
      <ul className="grid h-[var(--mobile-bottom-nav-height)] w-full grid-cols-4 gap-1 p-0.5">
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
              <LocalizedLink
                href={item.href}
                prefetch
                className={itemClassName}
                aria-current={isActive ? "page" : undefined}
                onClick={(event) => onNavClick(item.href, event)}
                onPointerEnter={() => warmRouteData(item.href, { locale, userId: user?.id })}
                onFocus={() => warmRouteData(item.href, { locale, userId: user?.id })}
              >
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
  const { locale, publicConfig } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];
  const pageCta = useBottomCtaState();
  const paymentMethods = resolvePaymentMethods(publicConfig);
  const successMatch = pathname.match(SUCCESS_PATH);
  const successOrderId = successMatch?.[1];
  const payMatch = pathname.match(PAY_PATH);
  const payOrderId = payMatch?.[1];
  const subPayMatch = pathname.match(SUB_PAY_PATH);
  const subPayOrderId = subPayMatch?.[1];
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

  const subFetcher = useCallback(() => {
    if (!subPayOrderId) return Promise.reject(new Error("missing id"));
    return apiFetch<SubscriptionOrder>(`/subscriptions/orders/${subPayOrderId}`);
  }, [subPayOrderId]);

  const { data: navSubOrder, reload: reloadNavSub } = useCachedQuery<SubscriptionOrder>(
    subPayOrderId ? `subscriptions:order:${subPayOrderId}` : null,
    subFetcher,
    { staleMs: 30_000, enabled: !!subPayOrderId },
  );

  useDomainEventReload(SUBSCRIPTIONS_DOMAIN_EVENTS, reloadNavSub, {
    scope: "subscriptions",
    debounceMs: 180,
    invalidatePrefix: subPayOrderId ? `subscriptions:order:${subPayOrderId}` : "subscriptions:",
    shouldHandle: (_event, data) => isSubscriptionScopedEvent(subPayOrderId ?? undefined, data),
    enabled: !!subPayOrderId,
  });

  // Until checkout order is loaded, keep the CTA; hide only once we know it's paid/cancelled.
  const awaiting = !navOrder || isOrderAwaitingPayment(navOrder);
  const subAwaiting = !navSubOrder || isSubscriptionAwaitingPayment(navSubOrder);

  // Page-registered CTA (e.g. withdraw continue / confirm) replaces the default nav.
  if (pageCta) {
    const secondaryClassName = cn(
      "flex h-[var(--mobile-bottom-nav-height)] min-w-0 flex-1 items-center justify-center rounded-full",
      "bg-surface-elevated text-sm font-semibold text-foreground",
      "transition hover:bg-surface-hover",
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      "disabled:pointer-events-none disabled:opacity-60",
    );
    const primaryClassName =
      pageCta.variant === "secondary" && !pageCta.secondary
        ? cn(secondaryClassName, "w-full flex-none")
        : cn(ctaClassName, pageCta.secondary && "min-w-0 flex-1");
    const primaryButton = (
      <button
        type="button"
        data-onboard="page-cta"
        className={primaryClassName}
        disabled={pageCta.disabled || pageCta.loading}
        aria-busy={pageCta.loading || undefined}
        onClick={pageCta.onClick}
      >
        {pageCta.loading ? (
          <Spinner size={22} className="text-current" label={pageCta.label} />
        ) : (
          pageCta.label
        )}
      </button>
    );
    const secondaryButton = pageCta.secondary ? (
      pageCta.secondary.label ? (
        <button
          type="button"
          className={secondaryClassName}
          disabled={pageCta.secondary.disabled || pageCta.secondary.loading}
          aria-busy={pageCta.secondary.loading || undefined}
          aria-label={pageCta.secondary.ariaLabel}
          onClick={pageCta.secondary.onClick}
        >
          {pageCta.secondary.loading ? (
            <Spinner size={22} className="text-current" label={pageCta.secondary.label} />
          ) : (
            pageCta.secondary.label
          )}
        </button>
      ) : (
        <button
          type="button"
          aria-label={pageCta.secondary.ariaLabel}
          disabled={pageCta.secondary.disabled}
          onClick={pageCta.secondary.onClick}
          className={cn(
            "flex h-[var(--mobile-bottom-nav-height)] w-[var(--mobile-bottom-nav-height)] shrink-0 items-center justify-center rounded-full",
            "bg-nav-active text-foreground transition hover:bg-surface-hover",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "disabled:pointer-events-none disabled:opacity-60",
          )}
        >
          {pageCta.secondary.icon === "copy" ? (
            <CopySimple size={21} weight="bold" aria-hidden />
          ) : null}
        </button>
      )
    ) : null;

    return (
      <NavCtaFrame label={pageCta.label}>
        <div className="flex gap-2">
          {pageCta.secondaryFirst && secondaryButton ? secondaryButton : primaryButton}
          {pageCta.secondaryFirst && secondaryButton ? primaryButton : secondaryButton}
        </div>
      </NavCtaFrame>
    );
  }

  if (successOrderId && awaiting) {
    const amount = navOrder?.amount_fiat || "";
    const currency = navOrder?.fiat_currency || "UZS";
    return (
      <NavCtaFrame label={t.payCta}>
        <button
          type="button"
          className={ctaClassName}
          disabled={!navOrder}
          onClick={() => {
            void startPayFlow(
              {
                kind: "order",
                id: successOrderId,
                amount: String(amount),
                currency: String(currency),
                payPath: `/orders/${successOrderId}/pay`,
              },
              paymentMethods,
              (path) => router.push(path),
            ).catch((error) => showApiErrorToast(error, locale));
          }}
        >
          {t.payCta}
        </button>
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

  if (subPayOrderId && subAwaiting) {
    const cardNumber = navSubOrder?.payment?.card?.number;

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

  if (!isDefaultNavPath(pathname)) return null;

  return <DefaultNav pathname={pathname} />;
}
