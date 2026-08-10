/** Persist NFT catalog scroll so back-from-detail restores position. */

const SCROLL_KEY = "nfts:list:scroll:v1";

export type NftListScrollState = {
  windowY: number;
  mainY: number;
};

function stripLang(pathname: string): string {
  return pathname.replace(/^\/(en|ru|uz)(?=\/|$)/, "") || "/";
}

export function isNftsListPath(pathname: string): boolean {
  return stripLang(pathname) === "/nfts";
}

export function isNftDetailPath(pathname: string): boolean {
  return /^\/nfts\/[^/]+$/.test(stripLang(pathname));
}

export function saveNftsListScroll(): void {
  if (typeof window === "undefined") return;
  try {
    const main = document.getElementById("app-main");
    const state: NftListScrollState = {
      windowY: window.scrollY || document.documentElement.scrollTop || 0,
      mainY: main ? main.scrollTop : 0,
    };
    sessionStorage.setItem(SCROLL_KEY, JSON.stringify(state));
  } catch {
    /* ignore quota / private mode */
  }
}

export function readNftsListScroll(): NftListScrollState | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(SCROLL_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as NftListScrollState;
    if (typeof parsed?.windowY !== "number" || typeof parsed?.mainY !== "number") {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function clearNftsListScroll(): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(SCROLL_KEY);
  } catch {
    /* ignore */
  }
}

export function restoreNftsListScroll(state: NftListScrollState): void {
  const apply = () => {
    window.scrollTo(0, state.windowY);
    document.documentElement.scrollTop = state.windowY;
    document.body.scrollTop = state.windowY;
    const main = document.getElementById("app-main");
    if (main) main.scrollTop = state.mainY;
  };
  apply();
  window.requestAnimationFrame(() => {
    apply();
    window.requestAnimationFrame(apply);
  });
  window.setTimeout(apply, 0);
  window.setTimeout(apply, 50);
  window.setTimeout(apply, 120);
}
