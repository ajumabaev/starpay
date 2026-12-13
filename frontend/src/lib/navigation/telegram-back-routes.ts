export type BackRouteEntry =
  | { pattern: string; mode: "target"; target: string }
  /** Goes back in history, but falls back to `fallback` when there is nothing to go back to. */
  | { pattern: string; mode: "history"; fallback: string };

/** Routes where Telegram native back button is shown. */
export const TELEGRAM_BACK_ROUTES: BackRouteEntry[] = [
  { pattern: "/orders/:id/success", mode: "history", fallback: "/shop" },
  { pattern: "/orders/:id/pay", mode: "history", fallback: "/orders/:id" },
  // List tabs before `/orders/:id` so "all" / "completed" / "cancelled" are not treated as ids.
  { pattern: "/orders/all", mode: "target", target: "/profile" },
  { pattern: "/orders/completed", mode: "target", target: "/profile" },
  { pattern: "/orders/cancelled", mode: "target", target: "/profile" },
  { pattern: "/orders/:id", mode: "history", fallback: "/orders/all" },
  { pattern: "/orders", mode: "target", target: "/profile" },
  { pattern: "/stars", mode: "target", target: "/shop" },
  { pattern: "/premium", mode: "target", target: "/shop" },
  { pattern: "/gifts/:id", mode: "history", fallback: "/gifts" },
  { pattern: "/rewards/spend-gifts/claims/:claimId/success", mode: "target", target: "/shop" },
  { pattern: "/rewards/spend-gifts/:tierId", mode: "history", fallback: "/shop" },
  { pattern: "/nfts/:id", mode: "history", fallback: "/nfts" },
  { pattern: "/inventory/owned", mode: "target", target: "/profile" },
  { pattern: "/inventory/gifts/:giftId/success", mode: "target", target: "/inventory/gifts" },
  { pattern: "/inventory/gifts/:giftId", mode: "history", fallback: "/inventory/gifts" },
  { pattern: "/inventory/gifts", mode: "target", target: "/profile" },
  { pattern: "/inventory/premium/:months/success", mode: "target", target: "/inventory/premium" },
  { pattern: "/inventory/premium/:months", mode: "history", fallback: "/inventory/premium" },
  { pattern: "/inventory/premium", mode: "target", target: "/profile" },
  { pattern: "/inventory/history", mode: "target", target: "/profile" },
  { pattern: "/inventory/:id/withdraw", mode: "history", fallback: "/inventory/:id" },
  { pattern: "/inventory/:id", mode: "history", fallback: "/inventory/owned" },
  { pattern: "/inventory", mode: "target", target: "/profile" },
  { pattern: "/balance/topup/:id/pay", mode: "history", fallback: "/balance/topup" },
  { pattern: "/balance/topup", mode: "target", target: "/balance" },
  { pattern: "/balance/incoming", mode: "target", target: "/shop" },
  { pattern: "/balance/outgoing", mode: "target", target: "/shop" },
  { pattern: "/balance", mode: "target", target: "/shop" },
  { pattern: "/profile/language", mode: "target", target: "/profile/settings" },
  { pattern: "/profile/currency", mode: "target", target: "/profile/settings" },
  { pattern: "/profile/privacy", mode: "target", target: "/profile/settings" },
  { pattern: "/profile/promocode", mode: "target", target: "/profile" },
  { pattern: "/profile/settings", mode: "target", target: "/profile" },
  { pattern: "/profile", mode: "target", target: "/shop" },
  { pattern: "/referral", mode: "target", target: "/profile" },
  { pattern: "/subscriptions/orders/:id/pay", mode: "target", target: "/subscriptions" },
  { pattern: "/subscriptions", mode: "target", target: "/profile" },
  { pattern: "/rating", mode: "target", target: "/shop" },
  { pattern: "/tasks/giveaways/:id", mode: "target", target: "/tasks/giveaways" },
  { pattern: "/tasks/giveaways", mode: "target", target: "/shop" },
  { pattern: "/tasks/special", mode: "target", target: "/shop" },
  { pattern: "/tasks/referrals", mode: "target", target: "/shop" },
  { pattern: "/tasks/buys", mode: "target", target: "/shop" },
  { pattern: "/tasks", mode: "target", target: "/shop" },
  { pattern: "/rewards/withdraw/success", mode: "target", target: "/balance" },
  { pattern: "/rewards/withdraw", mode: "target", target: "/balance" },
];

/** Replace `:param` tokens in a template using values matched from `pathname` via `pattern`. */
export function resolveRouteParams(template: string, pathname: string, pattern: string): string {
  const routeParts = pattern.split("/");
  const locationParts = pathname.split("/");
  let result = template;
  for (let i = 0; i < routeParts.length; i++) {
    const part = routeParts[i];
    if (part?.startsWith(":")) {
      result = result.split(part).join(locationParts[i] ?? "");
    }
  }
  return result;
}

export function matchBackRoute(pathname: string, pattern: string): boolean {
  if (pattern.includes(":")) {
    const routeParts = pattern.split("/");
    const locationParts = pathname.split("/");
    if (routeParts.length !== locationParts.length) return false;
    return routeParts.every((part, index) => part.startsWith(":") || part === locationParts[index]);
  }
  return pathname === pattern || pathname.startsWith(`${pattern}/`);
}

export function findBackRoute(pathname: string): BackRouteEntry | undefined {
  return TELEGRAM_BACK_ROUTES.find(({ pattern }) => matchBackRoute(pathname, pattern));
}
