export const DEFAULT_INVENTORY_DEPOSIT_GIFT_GUIDE_IMAGES = [
  "/inventory/deposit-guide/step-1.svg",
  "/inventory/deposit-guide/step-2.svg",
  "/inventory/deposit-guide/step-3.svg",
  "/inventory/deposit-guide/step-4.svg",
] as const;

export type InventoryDepositInfo = {
  username: string;
  gift_guide_images?: string[];
};

export function normalizeDepositGiftGuideImages(
  images: string[] | null | undefined,
): string[] {
  const urls = (images || []).map((item) => item.trim()).filter(Boolean);
  if (urls.length > 0) return urls;
  return [...DEFAULT_INVENTORY_DEPOSIT_GIFT_GUIDE_IMAGES];
}
