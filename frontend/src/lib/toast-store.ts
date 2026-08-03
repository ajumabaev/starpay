"use client";

/**
 * Toast store — same behavior as premium-service:
 * newest prepended, up to ~2 visible, older ones stack/exit with motion.
 */

type ToastType = "success" | "error" | "info" | "warning";

export type ToastItem = {
  id: string;
  message: string;
  type: ToastType;
  duration: number;
};

type Listener = () => void;

const ERROR_DEDUPE_MS = 1500;
const recentKeys = new Map<string, number>();
let activeToasts: ToastItem[] = [];
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l());
}

function shouldSkip(key: string, windowMs: number): boolean {
  const now = Date.now();
  const last = recentKeys.get(key);
  if (last !== undefined && now - last < windowMs) return true;
  recentKeys.set(key, now);
  if (recentKeys.size > 64) {
    for (const [k, at] of recentKeys) {
      if (now - at > windowMs) recentKeys.delete(k);
    }
  }
  return false;
}

export function subscribeToast(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getActiveToasts(): ToastItem[] {
  return activeToasts;
}

/** @deprecated use getActiveToasts — kept for any leftover callers */
export function getActiveToast(): ToastItem | null {
  return activeToasts[0] ?? null;
}

export function dismissToast(id?: string) {
  if (!id) {
    if (!activeToasts.length) return;
    activeToasts = [];
    emit();
    return;
  }
  const next = activeToasts.filter((t) => t.id !== id);
  if (next.length === activeToasts.length) return;
  activeToasts = next;
  emit();
}

/**
 * Show toast (premium-service semantics).
 * Pass `skipDedupe: true` for spam-friendly copy feedback.
 */
export function showToast(
  message: string,
  type: ToastType = "info",
  duration = 2200,
  dedupeKey?: string,
  skipDedupe = false,
) {
  const key = dedupeKey ?? `${type}:${message}`;
  const windowMs =
    dedupeKey?.startsWith("order-status:") || dedupeKey?.startsWith("order-failed:")
      ? 8_000
      : ERROR_DEDUPE_MS;
  if (!skipDedupe && dedupeKey && shouldSkip(key, windowMs)) return;
  // Success/info copy spam: skipDedupe true. Errors may pass dedupeKey.

  const id = Math.random().toString(36).slice(2);
  activeToasts = [{ id, message, type, duration }, ...activeToasts];
  emit();

  // Keep stack short like premium-service (trim after paint).
  window.setTimeout(() => {
    if (activeToasts.length > 2) {
      const last = activeToasts[activeToasts.length - 1];
      if (last) dismissToast(last.id);
    }
  }, 50);
}
