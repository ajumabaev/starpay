/** Persist NFT catalog scroll + UI so back-from-detail restores position. */

import {
  readCatalogScroll,
  removeCatalogKey,
  restoreCatalogScroll,
  saveCatalogScroll,
  type CatalogScrollState,
} from "@/lib/catalog-scroll";
import { stripLocale } from "@/lib/i18n/locale";

const SCROLL_KEY = "nfts:list:scroll:v1";
const FILTERS_KEY = "nfts:list:filters:v1";
const RETURN_PENDING_KEY = "nfts:list:return:v1";

export type NftListScrollState = CatalogScrollState;

export type NftListFiltersState = {
  q: string;
  sort: string;
  collection: string[];
  model: string[];
  backdrop: string[];
  symbol: string[];
};

export function isNftsListPath(pathname: string): boolean {
  return stripLocale(pathname) === "/nfts";
}

export function isNftDetailPath(pathname: string): boolean {
  return /^\/nfts\/[^/]+$/.test(stripLocale(pathname));
}

export function nftCatalogAnchorId(id: string): string {
  return `nft-card-${encodeURIComponent(id)}`;
}

export function saveNftsListScroll(anchorId?: string): void {
  saveCatalogScroll(SCROLL_KEY, anchorId);
}

export function readNftsListScroll(): NftListScrollState | null {
  return readCatalogScroll(SCROLL_KEY);
}

export function restoreNftsListScroll(state: NftListScrollState): () => void {
  return restoreCatalogScroll(state);
}

function writeJson(key: string, value: unknown): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* ignore */
  }
}

function readJson<T>(key: string): T | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

export function saveNftsListFilters(filters: NftListFiltersState): void {
  writeJson(FILTERS_KEY, filters);
}

export function readNftsListFilters(): NftListFiltersState | null {
  const parsed = readJson<NftListFiltersState>(FILTERS_KEY);
  if (!parsed || typeof parsed !== "object") return null;
  if (typeof parsed.q !== "string" || typeof parsed.sort !== "string") return null;
  if (
    !Array.isArray(parsed.collection) ||
    !Array.isArray(parsed.model) ||
    !Array.isArray(parsed.backdrop) ||
    !Array.isArray(parsed.symbol)
  ) {
    return null;
  }
  return parsed;
}

export function markNftsListReturnPending(): void {
  writeJson(RETURN_PENDING_KEY, true);
}

export function isNftsListReturnPending(): boolean {
  return readJson<boolean>(RETURN_PENDING_KEY) === true;
}

export function consumeNftsListReturnPending(): boolean {
  const pending = isNftsListReturnPending();
  if (pending) removeCatalogKey(RETURN_PENDING_KEY);
  return pending;
}

export function clearNftsListScroll(): void {
  removeCatalogKey(SCROLL_KEY);
  removeCatalogKey(RETURN_PENDING_KEY);
}

export function clearNftsListFilters(): void {
  removeCatalogKey(FILTERS_KEY);
}

export function clearNftsListSession(): void {
  clearNftsListScroll();
  clearNftsListFilters();
}
