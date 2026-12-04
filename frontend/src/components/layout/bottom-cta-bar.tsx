"use client";

import { CopySimple } from "@phosphor-icons/react";
import { usePathname } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { cn } from "@/lib/cn";
import { copyWithFeedback } from "@/lib/copy";
import { isOrderScopedEvent, ORDERS_DOMAIN_EVENTS, SUBSCRIPTIONS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useBottomCtaState } from "@/lib/hooks/use-bottom-cta";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { useVirtualKeyboardOpen } from "@/lib/hooks/use-virtual-keyboard";
import { dictionaries } from "@/lib/i18n";
import { stripLocale } from "@/lib/i18n/locale";
import { isOrderAwaitingPayment, type Order } from "@/lib/orders";
import { getActiveOverlayHidesNav, subscribeOverlay } from "@/lib/overlay-store";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import {
  isSubscriptionAwaitingPayment,
  isSubscriptionScopedEvent,
  type SubscriptionOrder,
} from "@/lib/subscriptions";

const SUCCESS_PATH = /^\/orders\/([^/]+)\/success\/?$/;
const PAY_PATH = /^\/orders\/([^/]+)\/pay\/?$/;
const SUB_PAY_PATH = /^\/subscriptions\/orders\/([^/]+)\/pay\/?$/;

const BOTTOM_CTA_SECONDARY_CLASS = cn(
  "flex h-[var(--mobile-bottom-nav-height)] min-w-0 flex-1 items-center justify-center rounded-full",
  "bg-surface-elevated text-sm font-semibold text-foreground",
  "transition hover:bg-surface-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
  "disabled:pointer-events-none disabled:opacity-60",
);

export const bottomCtaPrimaryClassName = cn(
  "flex h-[var(--mobile-bottom-nav-height)] w-full items-center justify-center rounded-full",
  "bg-primary text-sm font-semibold !text-primary-foreground",
  "transition hover:bg-primary-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
  "disabled:pointer-events-none disabled:opacity-60",
);

function useOverlayHidesNav() {
  return useSyncExternalStore(
    subscribeOverlay,
    () => getActiveOverlayHidesNav(),
    () => false,
  );
}

/** Desktop: hide CTAs under modals only (a focused input is not a soft keyboard). */
export function useBottomCtaOverlayHidden() {
  return useOverlayHidesNav();
}

/** Mobile: hide CTAs under modals and while the soft keyboard is up. */
export function useBottomCtaHidden() {
  const overlay = useOverlayHidesNav();
  const keyboard = useVirtualKeyboardOpen();
  return overlay || keyboard;
}

export type BottomCtaBarModel = {
  label: string;
  content: ReactNode;
};

/** Shared page / checkout bottom CTA (mobile floating nav + desktop main footer). */
export function useBottomCtaBar(): BottomCtaBarModel | null {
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

  const awaiting = !navOrder || isOrderAwaitingPayment(navOrder);
  const subAwaiting = !navSubOrder || isSubscriptionAwaitingPayment(navSubOrder);

  if (pageCta) {
    const primaryClassName =
      pageCta.variant === "secondary" && !pageCta.secondary
        ? cn(BOTTOM_CTA_SECONDARY_CLASS, "w-full flex-none")
        : cn(bottomCtaPrimaryClassName, pageCta.secondary && "min-w-0 flex-1");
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
          className={BOTTOM_CTA_SECONDARY_CLASS}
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

    return {
      label: pageCta.label,
      content: (
        <div className="flex gap-2">
          {pageCta.secondaryFirst && secondaryButton ? secondaryButton : primaryButton}
          {pageCta.secondaryFirst && secondaryButton ? primaryButton : secondaryButton}
        </div>
      ),
    };
  }

  if (successOrderId && awaiting) {
    const amount = navOrder?.amount_fiat || "";
    const currency = navOrder?.fiat_currency || "UZS";
    return {
      label: t.payCta,
      content: (
        <button
          type="button"
          className={bottomCtaPrimaryClassName}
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
      ),
    };
  }

  if (payOrderId && awaiting) {
    const cardNumber = navOrder?.payment?.card?.number;
    const copyCard = () => {
      if (!cardNumber) return;
      copyWithFeedback(cardNumber.replace(/\s|-/g, ""), t.cardCopied, t.actionFailed);
    };

    return {
      label: t.payCopyCard,
      content: (
        <button type="button" className={bottomCtaPrimaryClassName} disabled={!cardNumber} onClick={copyCard}>
          {t.payCopyCard}
        </button>
      ),
    };
  }

  if (subPayOrderId && subAwaiting) {
    const cardNumber = navSubOrder?.payment?.card?.number;
    const copyCard = () => {
      if (!cardNumber) return;
      copyWithFeedback(cardNumber.replace(/\s|-/g, ""), t.cardCopied, t.actionFailed);
    };

    return {
      label: t.payCopyCard,
      content: (
        <button type="button" className={bottomCtaPrimaryClassName} disabled={!cardNumber} onClick={copyCard}>
          {t.payCopyCard}
        </button>
      ),
    };
  }

  return null;
}

const BottomCtaBarContext = createContext<BottomCtaBarModel | null>(null);

export function BottomCtaBarProvider({ children }: { children: ReactNode }) {
  const bar = useBottomCtaBar();
  return <BottomCtaBarContext.Provider value={bar}>{children}</BottomCtaBarContext.Provider>;
}

export function useBottomCtaBarModel(): BottomCtaBarModel | null {
  return useContext(BottomCtaBarContext);
}