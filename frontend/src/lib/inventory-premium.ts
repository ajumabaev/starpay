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