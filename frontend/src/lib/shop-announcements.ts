import { warmImageUrl, warmImageUrls } from "@/lib/warm-media";

export type ShopAnnouncementHrefType = "external" | "internal";

export type ShopAnnouncementItem = {
  id: string;
  href: string;
  href_type: ShopAnnouncementHrefType;
  image_url: string;
  image_light_url: string;
  image_dark_url: string;
};

export type ShopAnnouncementsResponse = {
  items: ShopAnnouncementItem[];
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

/** Accept only backend-shaped slides with safe link targets and image URLs. */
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
    const href_type: ShopAnnouncementHrefType =
      row.href_type === "internal" || href.startsWith("/") ? "internal" : "external";
    const image_light_url = String(row.image_light_url ?? row.image_url ?? "").trim();
    const image_dark_url = String(row.image_dark_url ?? row.image_url ?? "").trim();
    const image_url = String(row.image_url ?? image_light_url ?? image_dark_url).trim();
    if (!id || !href || !image_url) continue;
    const hrefOk =
      href_type === "internal" ? isAllowedInternalPath(href) : isAllowedExternalUrl(href);
    if (!hrefOk) continue;
    if (
      !isAllowedAnnouncementImageUrl(image_url) ||
      !isAllowedAnnouncementImageUrl(image_light_url) ||
      !isAllowedAnnouncementImageUrl(image_dark_url)
    ) {
      continue;
    }
    out.push({
      id,
      href,
      href_type,
      image_url,
      image_light_url: image_light_url || image_url,
      image_dark_url: image_dark_url || image_url,
    });
  }
  return out;
}

export function pickShopAnnouncementImage(
  slide: ShopAnnouncementItem,
  appearance: "light" | "dark",
): string {
  return appearance === "dark" ? slide.image_dark_url : slide.image_light_url;
}

/** LCP-first warm: first slide immediately, then the rest (shop home / mini app). */
export function warmShopAnnouncementImages(
  slides: ShopAnnouncementItem[],
  appearance: "light" | "dark" = "light",
): void {
  if (!slides.length || typeof window === "undefined") return;
  const first = pickShopAnnouncementImage(slides[0]!, appearance);
  warmImageUrl(first);
  const alt =
    appearance === "dark" ? slides[0]!.image_light_url : slides[0]!.image_dark_url;
  if (alt !== first) warmImageUrl(alt);
  if (slides.length > 1) {
    warmImageUrls(
      slides.slice(1).flatMap((s) => [s.image_light_url, s.image_dark_url]),
      (slides.length - 1) * 2,
    );
  }
}

export function warmShopAnnouncementImagesFromCache(
  raw: ShopAnnouncementsResponse | null | undefined,
  appearance: "light" | "dark" = "light",
): void {
  warmShopAnnouncementImages(parseShopAnnouncementItems(raw), appearance);
}