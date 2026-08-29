import { apiFetch } from "@/lib/api";

export type OnboardingProgress = {
  pages: string[];
  elements: string[];
};

let pendingPages = new Set<string>();
let pendingElements = new Set<string>();
let flushTimer: ReturnType<typeof setTimeout> | null = null;
let inflight: Promise<void> | null = null;
let unloadHookInstalled = false;

function scheduleFlush() {
  if (flushTimer) return;
  flushTimer = setTimeout(() => {
    flushTimer = null;
    void flushOnboardingSync();
  }, 400);
}

export function queueOnboardingSync(partial: {
  pages?: string[];
  elements?: string[];
}) {
  for (const p of partial.pages ?? []) {
    const key = p.trim();
    if (key) pendingPages.add(key);
  }
  for (const e of partial.elements ?? []) {
    const key = e.trim();
    if (key) pendingElements.add(key);
  }
  scheduleFlush();
  ensureUnloadFlushHook();
}

export async function flushOnboardingSync(): Promise<void> {
  if (inflight) return inflight;
  if (pendingPages.size === 0 && pendingElements.size === 0) return;

  const pages = [...pendingPages];
  const elements = [...pendingElements];
  pendingPages = new Set();
  pendingElements = new Set();

  inflight = apiFetch<OnboardingProgress>("/me/onboarding", {
    method: "PATCH",
    body: JSON.stringify({ pages, elements }),
  })
    .then(() => undefined)
    .catch(() => {
      for (const p of pages) pendingPages.add(p);
      for (const e of elements) pendingElements.add(e);
      scheduleFlush();
    })
    .finally(() => {
      inflight = null;
    });

  return inflight;
}

function ensureUnloadFlushHook() {
  if (unloadHookInstalled || typeof window === "undefined") return;
  unloadHookInstalled = true;

  const flush = () => {
    if (flushTimer) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    void flushOnboardingSync();
  };

  window.addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flush();
  });
}
