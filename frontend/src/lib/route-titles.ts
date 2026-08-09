import { stripLocale } from "@/lib/i18n/locale";

/** Resolve AppHeader center title from a locale-stripped or full pathname. */
export function resolveAppHeaderTitle(
  pathname: string,
  t: Record<string, string>,
): string {
  const path = stripLocale(pathname);

  if (path === "/" || path === "") return t.homeTitle;
  if (path === "/stars") return t.productStars;
  if (path === "/premium") return t.productPremium;
  if (path === "/gifts") return t.productGifts;
  if (/^\/gifts\/[^/]+$/.test(path)) return t.productGifts;
  if (path === "/nfts") return t.productNfts;
  if (/^\/nfts\/[^/]+$/.test(path)) return t.productNfts;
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
  if (/^\/orders\/[^/]+$/.test(path)) return t.orderDetailTitle;
  if (path === "/profile") return t.profileTitle;
  if (path === "/profile/language") return t.profileLanguage;
  if (path === "/profile/currency") return t.profileCurrency;
  if (path === "/referral") return t.referralTitle;
  if (path === "/subscriptions") return t.subscriptionTitle;
  if (/^\/subscriptions\/orders\/[^/]+\/pay$/.test(path)) return t.payTitle;
  if (path === "/tasks" || path.startsWith("/tasks/")) return t.tasksTitle;
  if (path.startsWith("/rewards/withdraw")) return t.withdrawTitle;
  return t.navBrand;
}
