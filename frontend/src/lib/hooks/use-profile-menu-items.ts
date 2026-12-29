"use client";

import { useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { showApiErrorToast } from "@/lib/api-errors";
import { useSubscriptionsMe } from "@/lib/hooks/use-subscriptions-me";
import { dictionaries } from "@/lib/i18n";
import { applyExternalLinks, normalizeExternalUrl } from "@/lib/navigation/external-links";
import { startPayFlow } from "@/lib/payment-flow";
import { resolvePaymentMethods } from "@/lib/payment-methods";
import { isInstalledPwa } from "@/lib/pwa-display";
import { localizedPlanCopy } from "@/lib/subscriptions";

export type ProfileMenuItem = {
  id: string;
  label: string;
  href?: string;
  external?: boolean;
  newTab?: boolean;
  trailing?: string;
  interactive?: boolean;
  onClick?: () => void;
};

function subscribeDisplayMode(onChange: () => void): () => void {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => undefined;
  }
  const mq = window.matchMedia("(display-mode: standalone)");
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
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

export function useProfileMenuItems() {
  const { locale, publicConfig, user } = useAuth();
  const router = useLocalizedRouter();
  const t = dictionaries[locale];
  const { data: subMe, loading: subLoading } = useSubscriptionsMe();
  const paymentMethods = resolvePaymentMethods(publicConfig);
  const installedPwa = useSyncExternalStore(subscribeDisplayMode, isInstalledPwa, () => false);
  const hideInstall = installedPwa || Boolean(user?.pwa_installed);

  const supportUrl = normalizeExternalUrl(publicConfig?.support_url);
  const communityUrl = normalizeExternalUrl(publicConfig?.community_url);

  const accountItems: ProfileMenuItem[] = [
    { id: "referrals", label: t.profileReferrals, href: "/referral" },
  ];

  const active = subMe?.active ?? null;
  const pending = subMe?.pending_order ?? null;
  const subPending = subLoading && !subMe;

  if (subPending) {
    // Avoid flashing subscribe while loading.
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

  const subIdx = accountItems.findIndex(
    (item) => item.id === "subscription" || item.id === "subscribe",
  );
  const promoAt = subIdx >= 0 ? subIdx + 1 : 0;
  accountItems.splice(promoAt, 0, {
    id: "promocode",
    label: t.profilePromocode,
    href: "/profile/promocode",
  });

  const ordersItem: ProfileMenuItem = {
    id: "orders",
    label: t.navOrders,
    href: "/orders/all",
  };

  const inventoryItem: ProfileMenuItem = {
    id: "inventory",
    label: t.inventoryTitle,
    href: publicConfig?.nft_inventory_enabled ? "/inventory/owned" : "/inventory/gifts",
  };

  const quickAccessItems: ProfileMenuItem[] = [ordersItem, inventoryItem];

  const settingsItem: ProfileMenuItem = {
    id: "settings",
    label: t.profileSettings,
    href: "/profile/settings",
  };

  const installItem: ProfileMenuItem | null = hideInstall
    ? null
    : {
        id: "install",
        label: t.profileInstallApp,
        href: "/install",
        newTab: true,
      };

  const linkItems = applyExternalLinks<ProfileMenuItem>(
    [
      { id: "community", label: t.profileCommunity },
      { id: "support", label: t.profileSupport },
    ],
    {
      support: supportUrl,
      community: communityUrl,
    },
  );

  const groups: { id: string; items: ProfileMenuItem[] }[] = [
    { id: "quick-access", items: quickAccessItems },
    { id: "account", items: accountItems },
    { id: "settings", items: installItem ? [installItem, settingsItem] : [settingsItem] },
  ];

  return {
    groups,
    linkItems,
    subPending,
    settingsItem,
    installItem,
    ordersItem,
    inventoryItem,
    quickAccessItems,
    accountItems,
  };
}