import { warmImageUrl, warmImageUrls } from "@/lib/warm-media";

export type ShopAnnouncementHrefType = "external" | "internal";

export type ShopAnnouncementItem = {
  id: string;
  href: string;
  href_type: ShopAnnouncementHrefType;
  image_url: string;
};

export type ShopAnnouncementsPagedResponse = {
  items: ShopAnnouncementItem[];
  page: number;
  page_size: number;
  total: number;
  has_more: boolean;
};

function isAllowedExternalUrl(value: string): boolean {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

function isAllowedInternalPath(value: string): boolean {
  if (!value.startsWith("/") || value.startsWith("//")) return false;
  if (value.includes("..")) return false;
  if (value.startsWith("/api/") || value === "/api") return false;
  return true;
}

function isAllowedAnnouncementImageUrl(value: string): boolean {
  if (value.startsWith("/") && !value.startsWith("//") && !value.includes("..")) {
    return true;
  }
  return isAllowedExternalUrl(value);
}

/** Accept only backend-shaped slides with safe link targets and a single resolved image URL. */
export function parseShopAnnouncementItems(
  rows: ShopAnnouncementItem[] | null | undefined,
): ShopAnnouncementItem[] {
  if (!Array.isArray(rows) || rows.length === 0) return [];

  const out: ShopAnnouncementItem[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const id = String(row.id ?? "").trim();
    if (!id || seen.has(id)) continue;
    const href = String(row.href ?? "").trim();
    const href_type: ShopAnnouncementHrefType =
      row.href_type === "internal" || href.startsWith("/") ? "internal" : "external";
    const image_url = String(row.image_url ?? "").trim();
    if (!href || !image_url) continue;
    const hrefOk =
      href_type === "internal" ? isAllowedInternalPath(href) : isAllowedExternalUrl(href);
    if (!hrefOk) continue;
    if (!isAllowedAnnouncementImageUrl(image_url)) continue;
    seen.add(id);
    out.push({ id, href, href_type, image_url });
  }
  return out;
}

export function mergeShopAnnouncementItems(
  ...groups: ShopAnnouncementItem[][]
): ShopAnnouncementItem[] {
  const seen = new Set<string>();
  const out: ShopAnnouncementItem[] = [];
  for (const group of groups) {
    for (const item of group) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      out.push(item);
    }
  }
  return out;
}

/** LCP-first warm: first slide immediately, then neighbors (current theme already baked into image_url). */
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

export function warmShopAnnouncementImagesFromList(slides: ShopAnnouncementItem[]): void {
  warmShopAnnouncementImages(slides);
}