/** Shared catalog list scroll capture / restore (gifts + nfts). */

export type CatalogScrollState = {
  windowY: number;
  mainY: number;
  /** DOM id of the card that was opened — preferred restore target. */
  anchorId?: string;
};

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
    /* ignore */
  }
}

export function removeCatalogKey(key: string): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}

export function captureCatalogScroll(anchorId?: string): CatalogScrollState {
  const main = document.getElementById("app-main");
  return {
    windowY: window.scrollY || document.documentElement.scrollTop || 0,
    mainY: main ? main.scrollTop : 0,
    ...(anchorId ? { anchorId } : {}),
  };
}

export function saveCatalogScroll(storageKey: string, anchorId?: string): void {
  const next = captureCatalogScroll(anchorId);
  // Never clobber a good capture with zeros (detail layout often already reset).
  if (next.windowY <= 0 && next.mainY <= 0 && !anchorId) {
    const existing = readCatalogScroll(storageKey);
    if (existing && (existing.windowY > 0 || existing.mainY > 0 || existing.anchorId)) {
      return;
    }
  }
  // Keep previous anchor if this save has none (e.g. layout-effect re-save).
  if (!next.anchorId) {
    const existing = readCatalogScroll(storageKey);
    if (existing?.anchorId) next.anchorId = existing.anchorId;
  }
  writeJson(storageKey, next);
}

export function readCatalogScroll(storageKey: string): CatalogScrollState | null {
  const parsed = readJson<CatalogScrollState>(storageKey);
  if (!parsed) return null;
  if (typeof parsed.windowY !== "number" || typeof parsed.mainY !== "number") return null;
  if (parsed.anchorId != null && typeof parsed.anchorId !== "string") return null;
  return parsed;
}

function applyWindowScroll(state: CatalogScrollState): void {
  window.scrollTo(0, state.windowY);
  document.documentElement.scrollTop = state.windowY;
  document.body.scrollTop = state.windowY;
  const main = document.getElementById("app-main");
  if (main) main.scrollTop = state.mainY;
}

function tryAnchor(anchorId: string): boolean {
  const el = document.getElementById(anchorId);
  if (!el) return false;
  // Instant jump — smooth would fight retries.
  el.scrollIntoView({ block: "center", inline: "nearest", behavior: "auto" });
  return true;
}

/**
 * Restore after the list has (or will have) enough content.
 * Prefers scrolling the opened card into view; falls back to pixel offset.
 * Retries on rAF + ResizeObserver until success or timeout.
 */
export function restoreCatalogScroll(
  state: CatalogScrollState,
  opts?: { timeoutMs?: number },
): () => void {
  const timeoutMs = opts?.timeoutMs ?? 2500;
  let cancelled = false;
  let done = false;
  const started = performance.now();

  const finish = () => {
    done = true;
  };

  const tick = () => {
    if (cancelled || done) return;

    if (state.anchorId && tryAnchor(state.anchorId)) {
      finish();
      return;
    }

    const target = Math.max(state.windowY, state.mainY);
    const docH = document.documentElement.scrollHeight;
    const viewH = window.innerHeight || 1;
    const tallEnough = target <= 0 || docH >= target + viewH * 0.35;

    if (tallEnough || performance.now() - started > timeoutMs * 0.6) {
      applyWindowScroll(state);
      const y = window.scrollY || document.documentElement.scrollTop || 0;
      const close = Math.abs(y - state.windowY) < 12;
      // If still short, keep trying until timeout.
      if (close || (tallEnough && y > 0) || performance.now() - started > timeoutMs) {
        // One more pass after layout settles.
        window.requestAnimationFrame(() => {
          if (cancelled) return;
          if (state.anchorId) tryAnchor(state.anchorId);
          else applyWindowScroll(state);
          finish();
        });
        return;
      }
    }

    window.requestAnimationFrame(tick);
  };

  tick();

  const ro =
    typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(() => {
          if (!cancelled && !done) tick();
        })
      : null;
  ro?.observe(document.documentElement);

  const hardStop = window.setTimeout(() => {
    if (cancelled || done) return;
    if (state.anchorId) tryAnchor(state.anchorId);
    else applyWindowScroll(state);
    finish();
  }, timeoutMs);

  return () => {
    cancelled = true;
    window.clearTimeout(hardStop);
    ro?.disconnect();
  };
}
