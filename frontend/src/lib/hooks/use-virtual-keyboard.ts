"use client";

import { useSyncExternalStore } from "react";

/**
 * Soft-keyboard detection for Telegram / mobile WebViews.
 *
 * `visualViewport` alone is unreliable in Telegram: both innerHeight and
 * visualViewport often shrink together (gap ≈ 0). We combine:
 * 1) focused text field (instant, most reliable UX signal)
 * 2) Telegram viewportHeight vs viewportStableHeight
 * 3) shrink vs session baseline height
 */

const SHRINK_PX = 80;
const FOCUS_OUT_DELAY_MS = 180;

let keyboardOpen = false;
let baselineHeight = 0;
let focusOutTimer: number | null = null;
const listeners = new Set<() => void>();

/** Inputs inside this subtree should not hide bottom chrome on focus (giveaway ticket qty, etc.). */
function isKeepChromeField(el: EventTarget | null): boolean {
  if (!el || !(el instanceof HTMLElement)) return false;
  return Boolean(el.closest("[data-starpay-keyboard-keep-chrome]"));
}

function isTextField(el: EventTarget | null): boolean {
  if (!el || !(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  // Native <select> uses the OS picker — no soft keyboard; do not hide bottom nav.
  if (tag === "TEXTAREA") return true;
  if (tag === "INPUT") {
    const type = ((el as HTMLInputElement).type || "text").toLowerCase();
    return ![
      "button",
      "checkbox",
      "radio",
      "file",
      "submit",
      "reset",
      "image",
      "hidden",
      "range",
      "color",
    ].includes(type);
  }
  return el.isContentEditable;
}

function currentViewportHeight(): number {
  const vv = window.visualViewport?.height;
  if (typeof vv === "number" && vv > 0) return vv;
  return window.innerHeight || 0;
}

function telegramKeyboardOpen(): boolean {
  const tg = window.Telegram?.WebApp as
    | { viewportHeight?: number; viewportStableHeight?: number }
    | undefined;
  const h = Number(tg?.viewportHeight);
  const stable = Number(tg?.viewportStableHeight);
  if (!Number.isFinite(h) || !Number.isFinite(stable) || stable <= 0) return false;
  return stable - h >= SHRINK_PX;
}

function baselineKeyboardOpen(): boolean {
  const h = currentViewportHeight();
  if (h <= 0) return false;
  // Grow baseline only when no text field is focused (avoid locking to keyboard height).
  if (!isTextField(document.activeElement) && h > baselineHeight) {
    baselineHeight = h;
  }
  if (baselineHeight <= 0) {
    baselineHeight = h;
    return false;
  }
  return baselineHeight - h >= SHRINK_PX;
}

function readOpen(): boolean {
  if (typeof window === "undefined") return false;
  const active = document.activeElement;
  if (isTextField(active) && !isKeepChromeField(active)) return true;
  if (telegramKeyboardOpen()) return true;
  if (baselineKeyboardOpen()) return true;
  return false;
}

function setOpen(next: boolean) {
  if (next === keyboardOpen) return;
  keyboardOpen = next;
  if (typeof document !== "undefined") {
    document.documentElement.classList.toggle("starpay-keyboard-open", next);
  }
  listeners.forEach((l) => l());
}

function emit() {
  setOpen(readOpen());
}

function onFocusIn() {
  if (focusOutTimer != null) {
    window.clearTimeout(focusOutTimer);
    focusOutTimer = null;
  }
  emit();
}

function onFocusOut() {
  // Let focus move between fields without flashing the nav.
  if (focusOutTimer != null) window.clearTimeout(focusOutTimer);
  focusOutTimer = window.setTimeout(() => {
    focusOutTimer = null;
    emit();
  }, FOCUS_OUT_DELAY_MS);
}

function onOrientation() {
  baselineHeight = 0;
  emit();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1 && typeof window !== "undefined") {
    const vv = window.visualViewport;
    vv?.addEventListener("resize", emit);
    vv?.addEventListener("scroll", emit);
    window.addEventListener("resize", emit);
    window.addEventListener("orientationchange", onOrientation);
    window.addEventListener("focusin", onFocusIn);
    window.addEventListener("focusout", onFocusOut);
    window.Telegram?.WebApp?.onEvent?.("viewportChanged", emit);
  }
  queueMicrotask(emit);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && typeof window !== "undefined") {
      const vv = window.visualViewport;
      vv?.removeEventListener("resize", emit);
      vv?.removeEventListener("scroll", emit);
      window.removeEventListener("resize", emit);
      window.removeEventListener("orientationchange", onOrientation);
      window.removeEventListener("focusin", onFocusIn);
      window.removeEventListener("focusout", onFocusOut);
      window.Telegram?.WebApp?.offEvent?.("viewportChanged", emit);
      if (focusOutTimer != null) {
        window.clearTimeout(focusOutTimer);
        focusOutTimer = null;
      }
      document.documentElement.classList.remove("starpay-keyboard-open");
    }
  };
}

function getSnapshot() {
  return keyboardOpen;
}

function getServerSnapshot() {
  return false;
}

/** True while the soft keyboard is likely open. */
export function useVirtualKeyboardOpen(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
