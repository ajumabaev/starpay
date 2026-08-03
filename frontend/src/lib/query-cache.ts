"use client";

type CacheEntry = {
  data: unknown;
  updatedAt: number;
};

type CacheBucket = {
  store: Map<string, CacheEntry>;
  inflight: Map<string, Promise<unknown>>;
};

/**
 * Survive Next.js Fast Refresh / HMR in dev — otherwise every hot reload
 * wipes the Map and pages flash skeletons even with data already known.
 */
function getBucket(): CacheBucket {
  const g = globalThis as typeof globalThis & { __bitzQueryCache?: CacheBucket };
  if (!g.__bitzQueryCache) {
    g.__bitzQueryCache = {
      store: new Map(),
      inflight: new Map(),
    };
  }
  return g.__bitzQueryCache;
}

export function peekQueryCache<T>(key: string): T | undefined {
  const hit = getBucket().store.get(key);
  return hit ? (hit.data as T) : undefined;
}

export function writeQueryCache<T>(key: string, data: T): void {
  getBucket().store.set(key, { data, updatedAt: Date.now() });
}

export function invalidateQueryCache(prefixOrKey?: string): void {
  const { store, inflight } = getBucket();
  if (!prefixOrKey) {
    store.clear();
    // Drop in-flight fetches too — otherwise a stale promise can rewrite the cache
    // after SSE invalidation and freeze the UI on an old order status.
    inflight.clear();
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
