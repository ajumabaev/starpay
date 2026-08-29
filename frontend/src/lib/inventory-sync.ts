"use client";

import { publishLocalDomainEvent } from "@/lib/domain-events";
import {
  INVENTORY_CHANGED,
  noteLocalDomainMutation,
  type DomainSyncScope,
} from "@/lib/domain-sync";
import { nftRouteId, type NftListing } from "@/lib/nfts";
import {
  markQueryCacheStale,
  patchPagedQueryCache,
  removePagedQueryItem,
} from "@/lib/query-cache";

export type InventoryMutationAction = "buy" | "list" | "price" | "unlist" | "withdraw";

/**
 * After a successful inventory API mutation: soft-stale caches, notify mounted
 * lists via domain event (same pattern as balance withdraw).
 */
export function notifyInventoryMutation(opts: {
  slug?: string;
  action: InventoryMutationAction;
  /** Buyer Stars debit — refresh header balance. */
  refreshRewards?: boolean;
}) {
  const scopes: DomainSyncScope[] = ["inventory"];
  if (opts.refreshRewards) scopes.push("rewards", "wallet");
  noteLocalDomainMutation(scopes);
  markQueryCacheStale("inventory:");
  markQueryCacheStale("nfts:");
  markQueryCacheStale("inventory:history");
  if (opts.refreshRewards) markQueryCacheStale("rewards:");
  publishLocalDomainEvent(INVENTORY_CHANGED, {
    slug: opts.slug || "",
    action: opts.action,
  });
}

/** Bought or unlisted — drop from marketplace grid immediately. */
export function removeNftFromMarketplaceCaches(slug: string) {
  const id = slug.trim();
  if (!id) return;
  removePagedQueryItem<NftListing>("nfts:list:", (item) => nftRouteId(item) === id);
}

/** New listing — prepend to marketplace grids immediately. */
export function upsertNftInMarketplaceCaches(nft: NftListing) {
  const id = nftRouteId(nft);
  if (!id) return;
  patchPagedQueryCache<NftListing>("nfts:list:", (items) => {
    const rest = items.filter((row) => nftRouteId(row) !== id);
    return [nft, ...rest];
  });
}

/** Withdrawn or sold — remove from owned inventory grid. */
export function removeNftFromOwnedInventoryCaches(slug: string) {
  const id = slug.trim();
  if (!id) return;
  removePagedQueryItem<NftListing>("inventory:list:", (item) => nftRouteId(item) === id);
}

/** Purchased — prepend to owned inventory grids immediately. */
export function prependOwnedInventoryCaches(nft: NftListing) {
  const id = nftRouteId(nft);
  if (!id) return;
  patchPagedQueryCache<NftListing>("inventory:list:", (items) => {
    const rest = items.filter((row) => nftRouteId(row) !== id);
    return [nft, ...rest];
  });
}

/** List / price / unlist — patch owned row in-place (badge, status). */
export function patchOwnedInventoryCaches(slug: string, patch: Partial<NftListing>) {
  const id = slug.trim();
  if (!id) return;
  patchPagedQueryCache<NftListing>("inventory:list:", (items) =>
    items.map((row) => (nftRouteId(row) === id ? { ...row, ...patch } : row)),
  );
}
