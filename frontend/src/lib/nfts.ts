export type NftCollectionOption = {
  address: string;
  name: string;
};

export type NftListing = {
  id?: string;
  slug?: string;
  /** Alias of slug for list keys / route compatibility. */
  address: string;
  index?: number;
  display_number?: number | null;
  name: string;
  title?: string;
  description?: string;
  collection_address?: string;
  collection_name?: string;
  image_url?: string;
  preview_url?: string;
  thumb_url?: string;
  animated_url?: string;
  lottie_url?: string;
  is_animated?: boolean;
  telegram_url?: string;
  model?: string;
  backdrop?: string;
  symbol?: string;
  stars_price?: number;
  amount_ton?: string;
  amount_fiat?: string;
  amount_fiat_before_discount?: string;
  subscription_discount_percent?: string;
  fiat_currency?: string;
  verified?: boolean;
  purchase_available?: boolean;
};

export type NftsPage = {
  page: number;
  page_size: number;
  total: number;
  items: NftListing[];
  collections: NftCollectionOption[];
  facets?: {
    collections?: NftCollectionOption[];
    models?: string[];
    backdrops?: string[];
    symbols?: string[];
  };
  purchase_available?: boolean;
  expanding?: boolean;
};

export type NftFacetsPayload = {
  collections: NftCollectionOption[];
  models: string[];
  backdrops: string[];
  symbols: string[];
};

export const NFT_FACETS_CACHE_KEY = "nfts:facets:v1";

export function mapNftFacetsPayload(data: {
  collections?: NftCollectionOption[];
  models?: string[];
  backdrops?: string[];
  symbols?: string[];
}): {
  collections: { value: string; label: string }[];
  models: { value: string; label: string }[];
  backdrops: { value: string; label: string }[];
  symbols: { value: string; label: string }[];
} {
  return {
    collections: (data.collections || []).map((c) => ({
      value: c.address,
      label: c.name || c.address,
    })),
    models: (data.models || []).map((m) => ({ value: m, label: m })),
    backdrops: (data.backdrops || []).map((m) => ({ value: m, label: m })),
    symbols: (data.symbols || []).map((m) => ({ value: m, label: m })),
  };
}

export function nftRouteId(nft: Pick<NftListing, "slug" | "address" | "id">): string {
  return (nft.slug || nft.id || nft.address || "").trim();
}

/** Same-origin Fragment JPEG proxy — works inside Telegram WebView. */
export function nftPreviewProxyUrl(
  slug: string,
  opts?: { size?: "medium" | "large" },
): string {
  const key = (slug || "").trim();
  if (!key) return "";
  const size = opts?.size === "large" ? "large" : "medium";
  const qs = size === "large" ? "?size=large" : "";
  return `/api/nfts/${encodeURIComponent(key)}/preview-image${qs}`;
}

/** Same-origin Fragment Lottie proxy. */
export function nftLottieProxyUrl(slug: string): string {
  const key = (slug || "").trim();
  if (!key) return "";
  return `/api/nfts/${encodeURIComponent(key)}/lottie`;
}

export function nftShortId(
  nft: Pick<NftListing, "index" | "address" | "display_number" | "name" | "slug">,
): string {
  if (nft.display_number != null && Number.isFinite(Number(nft.display_number))) {
    return `#${nft.display_number}`;
  }
  const fromName = String(nft.name || "").match(/#\s*(\d+)/);
  if (fromName?.[1]) return `#${fromName[1]}`;
  if (nft.index != null && Number.isFinite(Number(nft.index)) && Number(nft.index) < 1_000_000) {
    return `#${nft.index}`;
  }
  const addr = nftRouteId(nft);
  return addr.length > 10 ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : addr;
}
