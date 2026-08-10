/** Persist gifts catalog scroll so back-from-detail restores position. */

import {
  readCatalogScroll,
  removeCatalogKey,
  restoreCatalogScroll,
  saveCatalogScroll,
  type CatalogScrollState,
} from "@/lib/catalog-scroll";
import { stripLocale } from "@/lib/i18n/locale";

const SCROLL_KEY = "gifts:list:scroll:v1";
const RETURN_PENDING_KEY = "gifts:list:return:v1";

export type GiftListScrollState = CatalogScrollState;

export function isGiftsListPath(pathname: string): boolean {
  return stripLocale(pathname) === "/gifts";
}

export function isGiftDetailPath(pathname: string): boolean {
  return /^\/gifts\/[^/]+$/.test(stripLocale(pathname));
}

export function giftCatalogAnchorId(giftId: string): string {
  return `gift-card-${encodeURIComponent(giftId)}`;
}

export function saveGiftsListScroll(anchorId?: string): void {
  saveCatalogScroll(SCROLL_KEY, anchorId);
}

export function readGiftsListScroll(): GiftListScrollState | null {
  return readCatalogScroll(SCROLL_KEY);
}

export function restoreGiftsListScroll(state: GiftListScrollState): () => void {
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

export function markGiftsListReturnPending(): void {
  writeJson(RETURN_PENDING_KEY, true);
}

export function isGiftsListReturnPending(): boolean {
  return readJson<boolean>(RETURN_PENDING_KEY) === true;
}

export function consumeGiftsListReturnPending(): boolean {
  const pending = isGiftsListReturnPending();
  if (pending) removeCatalogKey(RETURN_PENDING_KEY);
  return pending;
}

export function clearGiftsListScroll(): void {
  removeCatalogKey(SCROLL_KEY);
  removeCatalogKey(RETURN_PENDING_KEY);
}
