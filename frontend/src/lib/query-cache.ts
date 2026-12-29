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
  persistCatalogQueryCache(key, data);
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

const CATALOG_QC_SCHEMA = 1;
const CATALOG_QC_PREFIX = "starpay:qc:v1:";
const CATALOG_FIRST_PAGE = 12;
const CATALOG_QC_TTL_MS = 15 * 60 * 1000;
const PACKAGES_PERSIST_KEY = "home:packages";
const PREMIUM_QUOTE_PERSIST_PREFIX = "orders:quote:PREMIUM:";
export const PUBLIC_CONFIG_CACHE_KEY = "public:config";
const NFT_FACETS_PERSIST_KEY = "nfts:facets:v1";

type CatalogPersistEnvelope = {
  schema: number;
  userId: number;
  configVersion: number;
  name: string;
  updatedAt: number;
  data: unknown;
};

let persistUserId: number | null = null;
let persistConfigVersion: number | null = null;
let hydratingCatalogCache = false;

function catalogStorageKey(userId: number, configVersion: number, name: string): string {
  return `${CATALOG_QC_PREFIX}${userId}:${configVersion}:${name}`;
}

function catalogUserPrefix(userId: number): string {
  return `${CATALOG_QC_PREFIX}${userId}:`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function persistableCatalogName(key: string, userId: number): string | null {
  if (key === PUBLIC_CONFIG_CACHE_KEY) return key;
  if (key === NFT_FACETS_PERSIST_KEY) return key;
  if (key === PACKAGES_PERSIST_KEY) return key;
  if (key.startsWith(PREMIUM_QUOTE_PERSIST_PREFIX)) return key;
  if (key === `nfts:list:mix:${userId}`) return key;
  if (key.startsWith("gifts:list:") && key.endsWith(`:${userId}`)) return key;
  return null;
}

function firstPageCatalogData(name: string, data: unknown): unknown {
  if (
    name === PUBLIC_CONFIG_CACHE_KEY ||
    name === NFT_FACETS_PERSIST_KEY ||
    name === PACKAGES_PERSIST_KEY ||
    name.startsWith(PREMIUM_QUOTE_PERSIST_PREFIX)
  ) {
    return data;
  }
  if (!isRecord(data) || !Array.isArray(data.items)) return data;
  return {
    items: data.items.slice(0, CATALOG_FIRST_PAGE),
    total: typeof data.total === "number" ? data.total : data.items.length,
    page: 1,
  };
}

function isValidCatalogPayload(name: string, data: unknown): boolean {
  if (name === PUBLIC_CONFIG_CACHE_KEY) {
    return isRecord(data) && typeof data.maintenance_mode === "boolean";
  }
  if (name === NFT_FACETS_PERSIST_KEY) {
    return isRecord(data);
  }
  if (name === PACKAGES_PERSIST_KEY) {
    return isRecord(data) && Array.isArray(data.items);
  }
  if (name.startsWith(PREMIUM_QUOTE_PERSIST_PREFIX)) {
    return isRecord(data) && typeof data.amount_fiat === "string";
  }
  return isRecord(data) && Array.isArray(data.items);
}

function persistCatalogQueryCache(key: string, data: unknown): void {
  if (hydratingCatalogCache) return;
  if (typeof window === "undefined") return;
  if (persistUserId == null || persistConfigVersion == null) return;
  const name = persistableCatalogName(key, persistUserId);
  if (!name) return;
  const payload = firstPageCatalogData(name, data);
  if (!isValidCatalogPayload(name, payload)) return;
  const envelope: CatalogPersistEnvelope = {
    schema: CATALOG_QC_SCHEMA,
    userId: persistUserId,
    configVersion: persistConfigVersion,
    name,
    updatedAt: Date.now(),
    data: payload,
  };
  try {
    window.localStorage.setItem(
      catalogStorageKey(persistUserId, persistConfigVersion, name),
      JSON.stringify(envelope),
    );
  } catch {
    // Quota / private mode — keep the in-memory SWR cache.
  }
}

function parseCatalogEnvelope(
  raw: string,
  userId: number,
  configVersion: number,
): CatalogPersistEnvelope | null {
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed)) return null;
    if (parsed.schema !== CATALOG_QC_SCHEMA) return null;
    if (parsed.userId !== userId || parsed.configVersion !== configVersion) return null;
    if (typeof parsed.name !== "string" || !parsed.name) return null;
    if (typeof parsed.updatedAt !== "number" || !Number.isFinite(parsed.updatedAt)) return null;
    if (Date.now() - parsed.updatedAt > CATALOG_QC_TTL_MS) return null;
    if (!persistableCatalogName(parsed.name, userId)) return null;
    if (!isValidCatalogPayload(parsed.name, parsed.data)) return null;
    return {
      schema: CATALOG_QC_SCHEMA,
      userId,
      configVersion,
      name: parsed.name,
      updatedAt: parsed.updatedAt,
      data: parsed.data,
    };
  } catch {
    return null;
  }
}

/** Bind persist identity after auth. Guests must pass null so nothing is written. */
export function bindCatalogCacheIdentity(
  userId: number | null,
  configVersion: number | null,
): void {
  persistUserId = userId != null && userId > 0 ? userId : null;
  persistConfigVersion =
    persistUserId != null && configVersion != null && Number.isFinite(configVersion)
      ? Math.floor(configVersion)
      : null;
}

/** Hydrate catalog read models after auth when userId and configVersion are known. */
export function hydrateCatalogQueryCache(userId: number, configVersion: number): void {
  if (typeof window === "undefined") return;
  if (!(userId > 0) || !Number.isFinite(configVersion)) return;
  const prefix = `${CATALOG_QC_PREFIX}${userId}:${Math.floor(configVersion)}:`;
  hydratingCatalogCache = true;
  try {
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const storageKey = window.localStorage.key(i);
      if (!storageKey || !storageKey.startsWith(prefix)) continue;
      const raw = window.localStorage.getItem(storageKey);
      if (!raw) continue;
      const envelope = parseCatalogEnvelope(raw, userId, Math.floor(configVersion));
      if (!envelope) continue;
      if (peekQueryCache(envelope.name) !== undefined) continue;
      getBucket().store.set(envelope.name, {
        data: envelope.data,
        updatedAt: envelope.updatedAt,
      });
    }
  } catch {
    // Ignore unreadable storage.
  } finally {
    hydratingCatalogCache = false;
  }
}

/** Drop this user's persisted catalog keys. Does not touch another userId. */
export function clearCatalogQueryCache(userId: number): void {
  if (typeof window === "undefined") return;
  if (!(userId > 0)) return;
  const prefix = catalogUserPrefix(userId);
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const storageKey = window.localStorage.key(i);
      if (storageKey && storageKey.startsWith(prefix)) toRemove.push(storageKey);
    }
    for (const storageKey of toRemove) window.localStorage.removeItem(storageKey);
  } catch {
    // ignore
  }
  if (persistUserId === userId) {
    persistUserId = null;
    persistConfigVersion = null;
  }
}
