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
  if (urls.length >= 4) return urls.slice(0, 4);
  const out = [...urls];
  const defaults = DEFAULT_INVENTORY_DEPOSIT_GIFT_GUIDE_IMAGES;
  while (out.length < 4) {
    out.push(defaults[out.length]);
  }
  return out;
}
