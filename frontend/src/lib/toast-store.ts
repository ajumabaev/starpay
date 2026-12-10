"use client";

/**
 * Toast store — same behavior as premium-service:
 * newest prepended, up to ~2 visible, older ones stack/exit with motion.
 */

import type { ReactNode } from "react";

type ToastType = "success" | "error" | "info" | "warning";

export type ToastItem = {
  id: string;
  /** Plain text for dedupe / screen readers when ``content`` is set. */
  message: string;
  type: ToastType;
  duration: number;
  content?: ReactNode;
};

type Listener = () => void;

const DEFAULT_DEDUPE_MS = 2_000;
const ORDER_DEDUPE_MS = 8_000;
const recentKeys = new Map<string, number>();
let activeToasts: ToastItem[] = [];
const listeners = new Set<Listener>();
let toastSeq = 0;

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
 * Pass `skipDedupe: true` only for intentional spam (e.g. copy feedback).
 * Dedupe always runs on type+message (and optional dedupeKey) unless skipped —
 * previously it only ran when dedupeKey was set, which caused double toasts.
 */
export function showToast(
  message: string,
  type: ToastType = "info",
  duration = 2200,
  dedupeKey?: string,
  skipDedupe = false,
  content?: ReactNode,
) {
  const text = (message || "").trim();
  if (!text && !content) return;

  const fingerprint = `${type}:${text || dedupeKey || "rich"}`;
  const key = (dedupeKey || "").trim() || fingerprint;
  const windowMs =
    key.startsWith("order-status:") || key.startsWith("order-failed:") || key.startsWith("order-created:")
      ? ORDER_DEDUPE_MS
      : DEFAULT_DEDUPE_MS;

  if (!skipDedupe) {
    // Primary key (caller id or fingerprint).
    if (shouldSkip(key, windowMs)) return;
    // Same visible message under a different key (e.g. SSE with/without order_id).
    if (key !== fingerprint && shouldSkip(fingerprint, windowMs)) return;
  }

  toastSeq += 1;
  const id = `t${toastSeq}-${Math.random().toString(36).slice(2, 8)}`;
  activeToasts = [{ id, message: text, type, duration, content }, ...activeToasts];
  emit();

  // Keep stack short like premium-service (trim after paint).
  window.setTimeout(() => {
    if (activeToasts.length > 2) {
      const last = activeToasts[activeToasts.length - 1];
      if (last) dismissToast(last.id);
    }
  }, 50);
}
