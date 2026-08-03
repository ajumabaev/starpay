export type BackRouteEntry =
  | { pattern: string; mode: "target"; target: string }
  /** Goes back in history, but falls back to `fallback` when there is nothing to go back to. */
  | { pattern: string; mode: "history"; fallback: string };

/** Routes where Telegram native back button is shown. */
export const TELEGRAM_BACK_ROUTES: BackRouteEntry[] = [
  { pattern: "/orders/:id/success", mode: "history", fallback: "/" },
  { pattern: "/orders/:id/pay", mode: "history", fallback: "/orders/:id" },
  { pattern: "/orders/:id", mode: "history", fallback: "/orders" },
  { pattern: "/orders", mode: "target", target: "/" },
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
