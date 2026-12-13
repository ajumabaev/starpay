import type { TelegramGift } from "@/lib/gifts";

export const INVENTORY_GIFT_IN_STOCK_STATUS = "in_inventory";

export function isInventoryGiftInStock(item: Pick<InventoryGiftItem, "status">): boolean {
  const status = (item.status || "").trim();
  return !status || status === INVENTORY_GIFT_IN_STOCK_STATUS;
}

/** Ordinary Telegram gift row in user inventory (prize / spend / admin). */
export type InventoryGiftItem = {
  id: string;
  gift_id: string;
  title: string;
  star_count: number;
  source: string;
  status: string;
  is_animated?: boolean;
  thumb_url?: string | null;
  preview_url?: string | null;
  animated_url?: string | null;
  gift?: TelegramGift;
  recipient?: string;
  anonymous?: boolean;
  message?: string;
  completed_at?: string | null;
  created_at?: string | null;
};

export type InventoryGiftsPage = {
  items: InventoryGiftItem[];
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
};
