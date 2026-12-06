import { stripLocale } from "@/lib/i18n/locale";

const EXACT = new Set([
  "/orders",
  "/orders/all",
  "/orders/completed",
  "/orders/cancelled",
  "/profile",
  "/balance",
  "/balance/topup",
  "/balance/incoming",
  "/balance/outgoing",
  "/referral",
  "/subscriptions",
  "/inventory",
  "/inventory/owned",
  "/inventory/gifts",
  "/inventory/history",
]);

const PREFIXES = [
  "/orders/",
  "/profile/",
  "/balance/",
  "/rewards/",
  "/subscriptions/",
  "/inventory/",
  "/tasks/referrals",
] as const;

/** Browser guests must sign in before these shop routes (Mini App uses normal boot auth). */
export function isShopProtectedPath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  if (EXACT.has(path)) return true;
  return PREFIXES.some((prefix) => path.startsWith(prefix));
}