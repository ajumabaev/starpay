/** Persist gifts catalog scroll so back-from-detail restores position. */

import { stripLocale } from "@/lib/i18n/locale";

const SCROLL_KEY = "gifts:list:scroll:v1";
const RETURN_PENDING_KEY = "gifts:list:return:v1";

export type GiftListScrollState = {
  windowY: number;
  mainY: number;
};

export function isGiftsListPath(pathname: string): boolean {
  return stripLocale(pathname) === "/gifts";
}

export function isGiftDetailPath(pathname: string): boolean {
  return /^\/gifts\/[^/]+$/.test(stripLocale(pathname));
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

export function saveGiftsListScroll(): void {
  if (typeof window === "undefined") return;
  const main = document.getElementById("app-main");
  const next: GiftListScrollState = {
    windowY: window.scrollY || document.documentElement.scrollTop || 0,
    mainY: main ? main.scrollTop : 0,
  };
  // Layout effect on detail often runs after scroll already reset to 0 —
  // never clobber a good onClick capture with zeros.
  if (next.windowY <= 0 && next.mainY <= 0) {
    const existing = readGiftsListScroll();
    if (existing && (existing.windowY > 0 || existing.mainY > 0)) return;
  }
  writeJson(SCROLL_KEY, next);
}

export function readGiftsListScroll(): GiftListScrollState | null {
  const parsed = readJson<GiftListScrollState>(SCROLL_KEY);
  if (!parsed) return null;
  if (typeof parsed.windowY !== "number" || typeof parsed.mainY !== "number") return null;
  return parsed;
}

export function markGiftsListReturnPending(): void {
  writeJson(RETURN_PENDING_KEY, true);
}

export function isGiftsListReturnPending(): boolean {
  return readJson<boolean>(RETURN_PENDING_KEY) === true;
}

/** True once; clears the flag. */
export function consumeGiftsListReturnPending(): boolean {
  const pending = isGiftsListReturnPending();
  if (pending) removeKey(RETURN_PENDING_KEY);
  return pending;
}

export function clearGiftsListScroll(): void {
  removeKey(SCROLL_KEY);
  removeKey(RETURN_PENDING_KEY);
}

function applyScroll(state: GiftListScrollState): void {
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
export function restoreGiftsListScroll(state: GiftListScrollState): () => void {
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
