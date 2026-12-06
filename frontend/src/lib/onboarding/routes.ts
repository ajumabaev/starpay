/** Maps app paths to onboarding flow + page-ready id (tab routes share one flow). */
export type OnboardingRouteBinding = {
  flowId: string;
  readyPage: string;
};

const ROUTE_BINDINGS: Record<string, OnboardingRouteBinding> = {
  "/shop": { flowId: "/shop", readyPage: "/shop" },
  "/stars": { flowId: "/stars", readyPage: "/stars" },
  "/premium": { flowId: "/premium", readyPage: "/premium" },
  "/gifts": { flowId: "/gifts", readyPage: "/gifts" },
  "/nfts": { flowId: "/nfts", readyPage: "/nfts" },
  "/inventory/owned": { flowId: "/inventory/owned", readyPage: "/inventory/owned" },
  "/inventory/history": { flowId: "/inventory/history", readyPage: "/inventory/history" },
  "/balance": { flowId: "/balance", readyPage: "/balance" },
  "/balance/incoming": { flowId: "/balance", readyPage: "/balance/incoming" },
  "/balance/outgoing": { flowId: "/balance", readyPage: "/balance/outgoing" },
  "/balance/topup": { flowId: "/balance/topup", readyPage: "/balance/topup" },
  "/orders/all": { flowId: "/orders/all", readyPage: "/orders/all" },
  "/orders/completed": { flowId: "/orders/all", readyPage: "/orders/completed" },
  "/orders/cancelled": { flowId: "/orders/all", readyPage: "/orders/cancelled" },
  "/tasks": { flowId: "/tasks", readyPage: "/tasks" },
  "/tasks/giveaways": { flowId: "/tasks", readyPage: "/tasks/giveaways" },
  "/tasks/special": { flowId: "/tasks", readyPage: "/tasks" },
  "/tasks/referrals": { flowId: "/tasks", readyPage: "/tasks" },
  "/tasks/buys": { flowId: "/tasks", readyPage: "/tasks" },
  "/profile": { flowId: "/profile", readyPage: "/profile" },
  "/subscriptions": { flowId: "/subscriptions", readyPage: "/subscriptions" },
};

export const DEFERRED_ONBOARDING_FLOWS = new Set([
  "channel-subscribe",
  "inventory-deposit",
  "inventory-history-detail",
  "balance-ledger-detail",
  "nft-buy-confirm",
  "nft-sell-price",
  "nft-sell-confirm",
  "nft-withdraw-confirm",
  "nft-unlist-confirm",
  "profile-settings-language",
  "profile-settings-currency",
]);

const DETAIL_ROUTE_PATTERNS: { pattern: RegExp; binding: OnboardingRouteBinding }[] = [
  { pattern: /^\/gifts\/[^/]+$/, binding: { flowId: "/gifts/detail", readyPage: "/gifts/detail" } },
  { pattern: /^\/nfts\/[^/]+$/, binding: { flowId: "/nfts/detail", readyPage: "/nfts/detail" } },
  {
    pattern: /^\/inventory\/[^/]+$/,
    binding: { flowId: "/inventory/detail", readyPage: "/inventory/detail" },
  },
];

export function resolveOnboardingRouteBinding(pathname: string): OnboardingRouteBinding | null {
  const exact = ROUTE_BINDINGS[pathname];
  if (exact) return exact;
  for (const row of DETAIL_ROUTE_PATTERNS) {
    if (row.pattern.test(pathname)) return row.binding;
  }
  return null;
}

export function isDeferredOnboardingFlow(flowId: string): boolean {
  return DEFERRED_ONBOARDING_FLOWS.has(flowId);
}

/** Spotlight stays valid while the active flow matches the current route (or is sheet-deferred). */
export function flowMatchesPath(flowId: string, pathname: string): boolean {
  if (isDeferredOnboardingFlow(flowId)) return true;
  const binding = resolveOnboardingRouteBinding(pathname);
  return binding?.flowId === flowId;
}
