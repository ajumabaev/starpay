export type BackRouteEntry =
  | { pattern: string; mode: "target"; target: string }
  /** Goes back in history, but falls back to `fallback` when there is nothing to go back to. */
  | { pattern: string; mode: "history"; fallback: string };

/** Routes where Telegram native back button is shown. */
export const TELEGRAM_BACK_ROUTES: BackRouteEntry[] = [
  { pattern: "/orders/:id/success", mode: "history", fallback: "/" },
  { pattern: "/orders/:id/pay", mode: "history", fallback: "/orders/:id" },
  // List tabs before `/orders/:id` so "all" / "completed" / "cancelled" are not treated as ids.
  { pattern: "/orders/all", mode: "target", target: "/" },
  { pattern: "/orders/completed", mode: "target", target: "/" },
  { pattern: "/orders/cancelled", mode: "target", target: "/" },
  { pattern: "/orders/:id", mode: "history", fallback: "/orders/all" },
  { pattern: "/orders", mode: "target", target: "/" },
  { pattern: "/stars", mode: "target", target: "/" },
  { pattern: "/premium", mode: "target", target: "/" },
  { pattern: "/gifts/:id", mode: "history", fallback: "/gifts" },
  { pattern: "/nfts/:id", mode: "history", fallback: "/nfts" },
  { pattern: "/profile/language", mode: "target", target: "/profile" },
  { pattern: "/profile/currency", mode: "target", target: "/profile" },
  { pattern: "/profile", mode: "target", target: "/" },
  { pattern: "/referral", mode: "target", target: "/profile" },
  { pattern: "/subscriptions/orders/:id/pay", mode: "target", target: "/subscriptions" },
  { pattern: "/subscriptions", mode: "target", target: "/profile" },
  { pattern: "/tasks/special", mode: "target", target: "/" },
  { pattern: "/tasks/referrals", mode: "target", target: "/" },
  { pattern: "/tasks/buys", mode: "target", target: "/" },
  { pattern: "/tasks", mode: "target", target: "/" },
  { pattern: "/rewards/withdraw/success", mode: "target", target: "/profile" },
  { pattern: "/rewards/withdraw/confirm", mode: "target", target: "/rewards/withdraw" },
  { pattern: "/rewards/withdraw", mode: "target", target: "/profile" },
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
