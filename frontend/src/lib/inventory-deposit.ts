import { ensureHttpsMediaUrl } from "@/lib/gift-assets";

export const DEFAULT_INVENTORY_DEPOSIT_GIFT_GUIDE_IMAGES = [
  "/inventory/deposit-guide/step-1.jpg",
  "/inventory/deposit-guide/step-2.jpg",
  "/inventory/deposit-guide/step-3.jpg",
  "/inventory/deposit-guide/step-4.jpg",
] as const;

export type InventoryDepositInfo = {
  username: string;
  gift_guide_images?: string[];
};

export function normalizeDepositGiftGuideImages(
  images: string[] | null | undefined,
): string[] {
  const urls = (images || [])
    .map((item) => ensureHttpsMediaUrl(item.trim()) || "")
    .filter(Boolean);
  if (urls.length > 0) return urls;
  return [...DEFAULT_INVENTORY_DEPOSIT_GIFT_GUIDE_IMAGES];
}
