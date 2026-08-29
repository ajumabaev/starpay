"use client";

type CacheEntry = {
  data: unknown;
  updatedAt: number;
};

type CacheBucket = {
  store: Map<string, CacheEntry>;
  inflight: Map<string, Promise<unknown>>;
};

/** Module-level fallback for infinite lists (survives hard cache delete). */
const pagedLastByKey = new Map<string, unknown>();

type PagedCacheListener = (prefix: string) => void;
const pagedCacheListeners = new Set<PagedCacheListener>();

/** Live-sync mounted infinite lists when cache is patched (buy/sell/unlist). */
export function subscribePagedQueryCache(listener: PagedCacheListener): () => void {
  pagedCacheListeners.add(listener);
  return () => {
    pagedCacheListeners.delete(listener);
  };
}

function notifyPagedQueryCache(prefix: string): void {
  for (const listener of pagedCacheListeners) {
    listener(prefix);
  }
}

/**
 * Survive Next.js Fast Refresh / HMR in dev — otherwise every hot reload
 * wipes the Map and pages flash skeletons even with data already known.
 */
function getBucket(): CacheBucket {
  const g = globalThis as typeof globalThis & { __starpayQueryCache?: CacheBucket };
  if (!g.__starpayQueryCache) {
    g.__starpayQueryCache = {
      store: new Map(),
      inflight: new Map(),
    };
  }
  return g.__starpayQueryCache;
}

export function peekQueryCache<T>(key: string): T | undefined {
  const hit = getBucket().store.get(key);
  return hit ? (hit.data as T) : undefined;
}

export function writeQueryCache<T>(key: string, data: T): void {
  getBucket().store.set(key, { data, updatedAt: Date.now() });
}

export function peekPagedQueryLast<T>(key: string): T | undefined {
  return pagedLastByKey.get(key) as T | undefined;
}

export function writePagedQueryLast(key: string, data: unknown): void {
  pagedLastByKey.set(key, data);
}

/** Drop infinite-list session snapshots (used with {@link invalidateQueryCache}). */
export function clearPagedQueryCache(prefixOrKey?: string): void {
  if (!prefixOrKey) {
    pagedLastByKey.clear();
    return;
  }
  for (const key of [...pagedLastByKey.keys()]) {
    if (key === prefixOrKey || key.startsWith(prefixOrKey)) {
      pagedLastByKey.delete(key);
    }
  }
}

export type PagedCacheShape<T> = {
  items: T[];
  total: number;
  page?: number;
};

/** Patch infinite-list caches in both the global store and pagedLastByKey. */
export function patchPagedQueryCache<T>(
  prefix: string,
  mutator: (items: T[]) => T[],
): void {
  const apply = (key: string, entry: PagedCacheShape<T>) => {
    const nextItems = mutator([...entry.items]);
    if (nextItems.length === entry.items.length && nextItems.every((row, i) => row === entry.items[i])) {
      return;
    }
    const delta = nextItems.length - entry.items.length;
    const next: PagedCacheShape<T> = {
      items: nextItems,
      total: Math.max(nextItems.length, entry.total + delta),
      page: entry.page,
    };
    writeQueryCache(key, next);
    writePagedQueryLast(key, next);
  };

  for (const [key, raw] of pagedLastByKey.entries()) {
    if (!key.startsWith(prefix)) continue;
    const entry = raw as PagedCacheShape<T>;
    if (Array.isArray(entry?.items)) apply(key, entry);
  }

  patchQueryCacheByPrefix<PagedCacheShape<T>>(prefix, (entry) => {
    if (!Array.isArray(entry?.items)) return entry;
    const nextItems = mutator([...entry.items]);
    if (nextItems.length === entry.items.length && nextItems.every((row, i) => row === entry.items[i])) {
      return entry;
    }
    const delta = nextItems.length - entry.items.length;
    return {
      ...entry,
      items: nextItems,
      total: Math.max(nextItems.length, entry.total + delta),
    };
  });

  for (const [key, raw] of pagedLastByKey.entries()) {
    if (!key.startsWith(prefix)) continue;
    const fromStore = peekQueryCache<PagedCacheShape<T>>(key);
    if (fromStore) pagedLastByKey.set(key, fromStore);
  }

  notifyPagedQueryCache(prefix);
}

export function removePagedQueryItem<T>(prefix: string, shouldRemove: (item: T) => boolean): void {
  patchPagedQueryCache<T>(prefix, (items) => items.filter((item) => !shouldRemove(item)));
}

/**
 * Soft invalidate: keep data so remounts stay SWR (no skeleton), but force
 * background refetch on next useCachedQuery / reload.
 */
export function markQueryCacheStale(prefixOrKey?: string): void {
  const { store } = getBucket();
  if (!prefixOrKey) {
    for (const [key, entry] of store) {
      store.set(key, { ...entry, updatedAt: 0 });
    }
    return;
  }
  for (const [key, entry] of store) {
    if (key === prefixOrKey || key.startsWith(prefixOrKey)) {
      store.set(key, { ...entry, updatedAt: 0 });
    }
  }
}

/** Hard delete — logout / identity change only. Prefer {@link markQueryCacheStale}. */
export function invalidateQueryCache(prefixOrKey?: string): void {
  const { store, inflight } = getBucket();
  if (!prefixOrKey) {
    store.clear();
    inflight.clear();
    clearPagedQueryCache();
    return;
  }
  for (const key of [...store.keys()]) {
    if (key === prefixOrKey || key.startsWith(prefixOrKey)) {
      store.delete(key);
    }
  }
  for (const key of [...inflight.keys()]) {
    if (key === prefixOrKey || key.startsWith(prefixOrKey)) {
      inflight.delete(key);
    }
  }
  clearPagedQueryCache(prefixOrKey);
}

/** Patch cached entries whose keys start with `prefix`. Return null to delete. */
export function patchQueryCacheByPrefix<T>(
  prefix: string,
  patch: (data: T, key: string) => T | null,
): void {
  const { store } = getBucket();
  for (const key of [...store.keys()]) {
    if (!key.startsWith(prefix)) continue;
    const entry = store.get(key);
    if (!entry) continue;
    const next = patch(entry.data as T, key);
    if (next === null) store.delete(key);
    else store.set(key, { data: next, updatedAt: Date.now() });
  }
}

export function isQueryCacheFresh(key: string, staleMs: number): boolean {
  const hit = getBucket().store.get(key);
  if (!hit) return false;
  return Date.now() - hit.updatedAt < staleMs;
}

/** Deduped fetch + write. */
export async function fetchQueryCache<T>(key: string, fetcher: () => Promise<T>): Promise<T> {
  const bucket = getBucket();
  const existing = bucket.inflight.get(key);
  if (existing) return existing as Promise<T>;

  const promise = fetcher()
    .then((data) => {
      writeQueryCache(key, data);
      return data;
    })
    .finally(() => {
      bucket.inflight.delete(key);
    });

  bucket.inflight.set(key, promise);
  return promise;
}
