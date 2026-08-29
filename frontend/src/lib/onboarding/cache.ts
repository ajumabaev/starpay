import type { Me } from "@/components/auth-provider";

const STORAGE_PREFIX = "starpay:onboarding:v1:";

type StoredProgress = {
  pages: string[];
  elements: string[];
  updatedAt: number;
};

function storageKey(userId: number): string {
  return `${STORAGE_PREFIX}${userId}`;
}

function unionKeys(...lists: (string[] | undefined)[]): string[] {
  const out = new Set<string>();
  for (const list of lists) {
    for (const raw of list ?? []) {
      const key = raw.trim();
      if (key) out.add(key);
    }
  }
  return [...out];
}

function sameSet(a: string[] | undefined, b: string[]): boolean {
  const left = a ?? [];
  if (left.length !== b.length) return false;
  return b.every((item) => left.includes(item));
}

export function readOnboardingCache(userId: number): StoredProgress | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(storageKey(userId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredProgress;
    if (!parsed || !Array.isArray(parsed.pages) || !Array.isArray(parsed.elements)) {
      return null;
    }
    return {
      pages: unionKeys(parsed.pages),
      elements: unionKeys(parsed.elements),
      updatedAt: Number(parsed.updatedAt) || 0,
    };
  } catch {
    return null;
  }
}

export function writeOnboardingCache(userId: number, pages: string[], elements: string[]) {
  if (typeof window === "undefined") return;
  try {
    const payload: StoredProgress = {
      pages: unionKeys(pages),
      elements: unionKeys(elements),
      updatedAt: Date.now(),
    };
    localStorage.setItem(storageKey(userId), JSON.stringify(payload));
  } catch {
    // Private mode / quota — in-memory user state still holds progress this session.
  }
}

/** Union server /me with durable local progress (local wins for not-yet-synced items). */
export function mergeMeWithOnboardingCache(me: Me): Me {
  const cached = readOnboardingCache(me.id);
  if (!cached) return me;

  const pages = unionKeys(me.onboarding_pages_visited, cached.pages);
  const elements = unionKeys(me.onboarding_elements_seen, cached.elements);

  if (sameSet(me.onboarding_pages_visited, pages) && sameSet(me.onboarding_elements_seen, elements)) {
    return me;
  }

  return {
    ...me,
    onboarding_pages_visited: pages,
    onboarding_elements_seen: elements,
  };
}

export function onboardingProgressDiff(
  before: Me,
  after: Me,
): { pages: string[]; elements: string[] } {
  const pages = (after.onboarding_pages_visited ?? []).filter(
    (page) => !(before.onboarding_pages_visited ?? []).includes(page),
  );
  const elements = (after.onboarding_elements_seen ?? []).filter(
    (element) => !(before.onboarding_elements_seen ?? []).includes(element),
  );
  return { pages, elements };
}
