/**
 * Coordinates SSE-driven UI refresh with local mutations.
 *
 * - Local API success paths call {@link noteLocalDomainMutation} so the matching
 *   SSE burst does not double-fetch.
 * - EventStreamProvider keeps caches invalidated + header balance in sync.
 * - Pages use {@link useDomainEventReload} for live list refresh when mounted.
 * - {@link SSE_CONNECTED} covers missed pub/sub events after a reconnect.
 */

export type DomainSyncScope =
  | "wallet"
  | "orders"
  | "home"
  | "rewards"
  | "subscriptions"
  | "inventory";

const DEFAULT_SUPPRESS_MS = 2_000;
const suppressedUntil = new Map<DomainSyncScope, number>();

export function noteLocalDomainMutation(
  scopes: readonly DomainSyncScope[],
  ttlMs = DEFAULT_SUPPRESS_MS,
) {
  const until = Date.now() + ttlMs;
  for (const scope of scopes) {
    const prev = suppressedUntil.get(scope) ?? 0;
    if (until > prev) suppressedUntil.set(scope, until);
  }
}

export function isDomainMutationSuppressed(scope: DomainSyncScope): boolean {
  return Date.now() < (suppressedUntil.get(scope) ?? 0);
}

export const ORDER_STATUS_CHANGED = "order.status_changed";
export const REWARD_BALANCE_CHANGED = "reward.balance_changed";
export const REWARD_CLAIMED = "reward.claimed";
export const SUBSCRIPTION_STATUS_CHANGED = "subscription.status_changed";
export const CRYPTO_OPERATION_STATUS_CHANGED = "crypto.operation_status_changed";
export const INVENTORY_CHANGED = "inventory.changed";
export const SPEND_GIFT_CLAIM_STATUS_CHANGED = "spend_gift.claim_status_changed";
export const GIVEAWAY_TICKETS_CREDITED = "giveaway.tickets_credited";
export const GIVEAWAY_TICKETS_SPENT = "giveaway.tickets_spent";
export const GIVEAWAY_COMPLETED = "giveaway.completed";
export const GIVEAWAY_CANCELLED = "giveaway.cancelled";
/** All clients: top-buyers / prize ranks may have changed (global SSE fan-out). */
export const LEADERBOARD_UPDATED = "leaderboard.updated";
/** Client-side: stream (re)opened — safe to soft-resync (no Redis backlog). */
export const SSE_CONNECTED = "sse.connected";

export const LEADERBOARD_DOMAIN_EVENTS = [LEADERBOARD_UPDATED, SSE_CONNECTED] as const;

/** Events that mean order lists/details may be stale. */
export const ORDERS_DOMAIN_EVENTS = [ORDER_STATUS_CHANGED, SSE_CONNECTED] as const;

/** Events that mean rewards / tasks / referral may be stale. */
export const REWARDS_DOMAIN_EVENTS = [
  REWARD_BALANCE_CHANGED,
  REWARD_CLAIMED,
  CRYPTO_OPERATION_STATUS_CHANGED,
  SSE_CONNECTED,
] as const;

/** Events that mean subscription me / pay may be stale. */
export const SUBSCRIPTIONS_DOMAIN_EVENTS = [
  SUBSCRIPTION_STATUS_CHANGED,
  SSE_CONNECTED,
] as const;

/** Events that mean the home buy flow / spend gifts may want a soft refresh. */
export const HOME_DOMAIN_EVENTS = [
  ORDER_STATUS_CHANGED,
  SPEND_GIFT_CLAIM_STATUS_CHANGED,
  SSE_CONNECTED,
] as const;

/** Events that mean spend-gifts list/detail may be stale. */
export const SPEND_GIFTS_DOMAIN_EVENTS = [
  SPEND_GIFT_CLAIM_STATUS_CHANGED,
  SSE_CONNECTED,
] as const;

/** Events that mean giveaway ticket balance may be stale. */
export const GIVEAWAY_TICKETS_DOMAIN_EVENTS = [
  GIVEAWAY_TICKETS_CREDITED,
  GIVEAWAY_TICKETS_SPENT,
  GIVEAWAY_CANCELLED,
  SSE_CONNECTED,
] as const;

export const GIVEAWAYS_DOMAIN_EVENTS = [
  GIVEAWAY_TICKETS_SPENT,
  GIVEAWAY_COMPLETED,
  GIVEAWAY_CANCELLED,
  SSE_CONNECTED,
] as const;

export const INVENTORY_DOMAIN_EVENTS = [INVENTORY_CHANGED, SSE_CONNECTED] as const;

export function isOrdersDomainEvent(event: string): boolean {
  return event === ORDER_STATUS_CHANGED || event === SSE_CONNECTED;
}

export function isHomeDomainEvent(event: string): boolean {
  return (HOME_DOMAIN_EVENTS as readonly string[]).includes(event);
}

/** True when the event is for this order, or is a stream resync with no payload. */
export function isOrderScopedEvent(
  orderId: string | undefined,
  data: Record<string, unknown>,
): boolean {
  if (!orderId) return true;
  const eventOrderId = data.order_id;
  if (eventOrderId == null || eventOrderId === "") return true;
  return String(eventOrderId) === orderId;
}
