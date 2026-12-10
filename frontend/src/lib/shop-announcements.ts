import { warmImageUrl, warmImageUrls } from "@/lib/warm-media";

export type ShopAnnouncementItem = {
  id: string;
  href: string;
  image_url: string;
};

export type ShopAnnouncementsResponse = {
  items: ShopAnnouncementItem[];
};

/** Accept only backend-shaped slides with safe http(s) targets. */
export function parseShopAnnouncementItems(
  raw: ShopAnnouncementsResponse | null | undefined,
): ShopAnnouncementItem[] {
  const rows = raw?.items;
  if (!Array.isArray(rows) || rows.length === 0) return [];

  const out: ShopAnnouncementItem[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const id = String(row.id ?? "").trim();
    const href = String(row.href ?? "").trim();
    const image_url = String(row.image_url ?? "").trim();
    if (!id || !href || !image_url) continue;
    if (!isAllowedHttpUrl(href) || !isAllowedAnnouncementImageUrl(image_url)) continue;
    out.push({ id, href, image_url });
  }
  return out;
}

function isAllowedHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

/** Production CDN is https; design mocks may use same-origin ``/images/…``. */
function isAllowedAnnouncementImageUrl(value: string): boolean {
  if (value.startsWith("/") && !value.startsWith("//") && !value.includes("..")) {
    return true;
  }
  return isAllowedHttpUrl(value);
}

/** LCP-first warm: first slide immediately, then the rest (shop home / mini app). */
export function warmShopAnnouncementImages(slides: ShopAnnouncementItem[]): void {
  if (!slides.length || typeof window === "undefined") return;
  warmImageUrl(slides[0]!.image_url);
  if (slides.length > 1) {
    warmImageUrls(
      slides.slice(1).map((s) => s.image_url),
      slides.length - 1,
    );
  }
}

export function warmShopAnnouncementImagesFromCache(
  raw: ShopAnnouncementsResponse | null | undefined,
): void {
  warmShopAnnouncementImages(parseShopAnnouncementItems(raw));
}