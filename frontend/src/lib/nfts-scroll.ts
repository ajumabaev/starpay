/** Persist NFT catalog scroll + UI so back-from-detail restores position. */

import { stripLocale } from "@/lib/i18n/locale";

const SCROLL_KEY = "nfts:list:scroll:v1";
const FILTERS_KEY = "nfts:list:filters:v1";
const RETURN_PENDING_KEY = "nfts:list:return:v1";

export type NftListScrollState = {
  windowY: number;
  mainY: number;
};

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

function writeJson(key: string, value: unknown): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* ignore quota / private mode */
  }
}

function removeKey(key: string): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}

export function saveNftsListScroll(): void {
  if (typeof window === "undefined") return;
  const main = document.getElementById("app-main");
  const next: NftListScrollState = {
    windowY: window.scrollY || document.documentElement.scrollTop || 0,
    mainY: main ? main.scrollTop : 0,
  };
  // Layout effect on detail often runs after scroll already reset to 0 —
  // never clobber a good onClick capture with zeros.
  if (next.windowY <= 0 && next.mainY <= 0) {
    const existing = readNftsListScroll();
    if (existing && (existing.windowY > 0 || existing.mainY > 0)) return;
  }
  writeJson(SCROLL_KEY, next);
}

export function readNftsListScroll(): NftListScrollState | null {
  const parsed = readJson<NftListScrollState>(SCROLL_KEY);
  if (!parsed) return null;
  if (typeof parsed.windowY !== "number" || typeof parsed.mainY !== "number") return null;
  return parsed;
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

/** True once; clears the flag. */
export function consumeNftsListReturnPending(): boolean {
  const pending = isNftsListReturnPending();
  if (pending) removeKey(RETURN_PENDING_KEY);
  return pending;
}

export function clearNftsListScroll(): void {
  removeKey(SCROLL_KEY);
  removeKey(RETURN_PENDING_KEY);
}

/** Drop catalog UI state when leaving the NFT section entirely. */
export function clearNftsListFilters(): void {
  removeKey(FILTERS_KEY);
}

export function clearNftsListSession(): void {
  clearNftsListScroll();
  clearNftsListFilters();
}

function applyScroll(state: NftListScrollState): void {
  window.scrollTo(0, state.windowY);
  document.documentElement.scrollTop = state.windowY;
  document.body.scrollTop = state.windowY;
  const main = document.getElementById("app-main");
  if (main) main.scrollTop = state.mainY;
}

/**
 * Restore scroll, retrying until the document is tall enough (list paint)
 * or attempts run out.
 */
export function restoreNftsListScroll(state: NftListScrollState): () => void {
  let cancelled = false;
  let attempts = 0;
  const maxAttempts = 40;

  const tick = () => {
    if (cancelled) return;
    applyScroll(state);
    attempts += 1;
    const target = Math.max(state.windowY, state.mainY);
    const tallEnough =
      target <= 0 ||
      document.documentElement.scrollHeight >= target + window.innerHeight * 0.5;
    const closeEnough =
      Math.abs((window.scrollY || document.documentElement.scrollTop || 0) - state.windowY) < 8;
    if ((tallEnough && closeEnough) || attempts >= maxAttempts) return;
    window.requestAnimationFrame(tick);
  };

  tick();
  const t0 = window.setTimeout(tick, 0);
  const t1 = window.setTimeout(tick, 50);
  const t2 = window.setTimeout(tick, 120);
  const t3 = window.setTimeout(tick, 280);
  const t4 = window.setTimeout(tick, 500);

  return () => {
    cancelled = true;
    window.clearTimeout(t0);
    window.clearTimeout(t1);
    window.clearTimeout(t2);
    window.clearTimeout(t3);
    window.clearTimeout(t4);
  };
}
