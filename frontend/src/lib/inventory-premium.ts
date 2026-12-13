/** Grants in activation (`redeeming`) are omitted from the inventory list API. */
export const INVENTORY_PREMIUM_IN_STOCK_STATUS = "in_inventory";

export function isInventoryPremiumGrantInStock(
  grant: Pick<InventoryPremiumGrant, "status">,
): boolean {
  const status = (grant.status || "").trim();
  return !status || status === INVENTORY_PREMIUM_IN_STOCK_STATUS;
}

export type InventoryPremiumGrant = {
  id: string;
  premium_months: number;
  source: string;
  status: string;
  metadata?: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
};

export type InventoryPremiumPage = {
  items: InventoryPremiumGrant[];
  page: number;
  page_size: number;
  total: number;
  has_more?: boolean;
  unlocked?: boolean;
};