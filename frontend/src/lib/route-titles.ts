import { stripLocale } from "@/lib/i18n/locale";

/** Resolve AppHeader center title from a locale-stripped or full pathname. */
export function resolveAppHeaderTitle(
  pathname: string,
  t: Record<string, string>,
): string {
  const path = stripLocale(pathname);

  if (path === "/shop" || path === "/") return t.homeTitle;
  if (path === "/stars") return t.productStars;
  if (path === "/premium") return t.productPremium;
  if (path === "/gifts") return t.productGifts;
  if (/^\/gifts\/[^/]+$/.test(path)) return t.productGifts;
  if (path === "/nfts") return t.productNfts;
  if (/^\/nfts\/[^/]+$/.test(path)) return t.productNfts;
  if (
    path === "/inventory" ||
    path === "/inventory/owned" ||
    path === "/inventory/gifts" ||
    path === "/inventory/history"
  ) {
    return t.inventoryTitle;
  }
  if (/^\/inventory\/gifts\/[^/]+\/success$/.test(path)) return t.spendGiftSuccessHeader;
  if (/^\/inventory\/gifts\/[^/]+$/.test(path)) return t.inventoryWithdraw;
  if (/^\/inventory\/premium\/(3|6|12)\/success$/.test(path)) return t.inventoryPremiumSuccessHeader;
  if (/^\/inventory\/premium\/(3|6|12)$/.test(path)) return t.inventoryPremiumActivate;
  if (path === "/inventory/premium") return t.inventoryTitle;
  if (/^\/inventory\/[^/]+\/withdraw$/.test(path)) return t.inventoryWithdraw;
  if (/^\/inventory\/[^/]+$/.test(path)) return t.inventoryTitle;
  if (
    path === "/orders" ||
    path === "/orders/all" ||
    path === "/orders/completed" ||
    path === "/orders/cancelled"
  ) {
    return t.ordersTitle;
  }
  if (/^\/orders\/[^/]+\/pay$/.test(path)) return t.payTitle;
  if (/^\/orders\/[^/]+\/success$/.test(path)) return t.successTitle;
  if (/^\/rewards\/spend-gifts\/claims\/[^/]+\/success$/.test(path)) return t.spendGiftSuccessHeader;
  if (/^\/rewards\/spend-gifts\/[^/]+$/.test(path)) return t.spendGiftDetailTitle;
  if (/^\/orders\/[^/]+$/.test(path)) return t.orderDetailTitle;
  if (path === "/profile") return t.profileTitle;
  if (path === "/profile/promocode") return t.profilePromocode;
  if (path === "/profile/settings") return t.profileSettings;
  if (path === "/profile/language") return t.profileLanguage;
  if (path === "/profile/currency") return t.profileCurrency;
  if (path === "/profile/privacy") return t.profilePrivacy;
  if (path === "/balance" || path === "/balance/incoming" || path === "/balance/outgoing") {
    return t.balanceTitle;
  }
  if (path === "/balance/topup") return t.balanceTopUpTitle;
  if (/^\/balance\/topup\/[^/]+\/pay$/.test(path)) return t.balanceTopUpPayTitle;
  if (path === "/referral") return t.referralTitle;
  if (path === "/subscriptions") return t.subscriptionTitle;
  if (/^\/subscriptions\/orders\/[^/]+\/pay$/.test(path)) return t.payTitle;
  if (path === "/rating") return t.ratingTitle;
  if (/^\/tasks\/giveaways\/[^/]+$/.test(path)) return t.giveawayDetailTitle;
  if (path === "/tasks" || path.startsWith("/tasks/")) return t.tasksTitle;
  if (path.startsWith("/rewards/withdraw")) return t.withdrawTitle;
  return t.navBrand;
}
