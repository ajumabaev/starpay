import type { OnboardingRect } from "@/lib/onboarding/types";
import { OVERLAY_Z } from "@/lib/overlay-z-index";

export const ONBOARDING_VIEWPORT_INSET = 10;
/** Focused targets paint above the spotlight scrim (page chrome or sheet panel). */
export const ONBOARDING_FOCUS_Z = OVERLAY_Z.onboardingFocusRing;

export type FocusTransform = {
  scale: number;
  originX: string;
  originY: string;
};

/** Keep spotlight cutout inside the visible viewport. */
export function clampRectToViewport(
  rect: OnboardingRect,
  inset = ONBOARDING_VIEWPORT_INSET,
): OnboardingRect {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  let { top, left, width, height, radius } = rect;

  if (left < inset) {
    width -= inset - left;
    left = inset;
  }
  if (top < inset) {
    height -= inset - top;
    top = inset;
  }
  if (left + width > vw - inset) {
    width = Math.max(0, vw - inset - left);
  }
  if (top + height > vh - inset) {
    height = Math.max(0, vh - inset - top);
  }

  radius = Math.min(radius, width / 2, height / 2);
  return { top, left, width, height, radius };
}

function maxUniformScaleForOrigin(
  box: DOMRect,
  originX: number,
  originY: number,
  inset: number,
  vw: number,
  vh: number,
): number {
  const points = [
    { x: box.left, y: box.top },
    { x: box.right, y: box.top },
    { x: box.left, y: box.bottom },
    { x: box.right, y: box.bottom },
  ];

  let maxScale = Infinity;

  for (const { x, y } of points) {
    if (x !== originX) {
      const dx = x - originX;
      if (dx < 0) {
        maxScale = Math.min(maxScale, (inset - originX) / dx);
      } else {
        maxScale = Math.min(maxScale, (vw - inset - originX) / dx);
      }
    }
    if (y !== originY) {
      const dy = y - originY;
      if (dy < 0) {
        maxScale = Math.min(maxScale, (inset - originY) / dy);
      } else {
        maxScale = Math.min(maxScale, (vh - inset - originY) / dy);
      }
    }
  }

  if (!Number.isFinite(maxScale) || maxScale < 1) return 1;
  return maxScale;
}

function resolveOriginFraction(box: DOMRect, inset: number): { x: number; y: number } {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const edgeBand = 56;

  let x = 0.5;
  let y = 0.5;

  if (box.left <= inset + edgeBand) x = 0.12;
  else if (box.right >= vw - inset - edgeBand) x = 0.88;

  if (box.top <= inset + edgeBand) y = 0.12;
  else if (box.bottom >= vh - inset - edgeBand) y = 0.88;

  // Wide chrome — grow inward from the nearest vertical edge.
  if (box.width >= vw * 0.55) {
    x = box.left + box.width / 2 < vw / 2 ? 0.08 : 0.92;
  }

  // Bottom nav / CTA strip — grow upward.
  if (box.height <= 88 && box.bottom >= vh - inset - edgeBand) {
    y = 0.92;
  }

  return { x, y };
}

/** Scale + origin that keep the focused element inside the viewport. */
export function resolveSafeFocusTransform(
  el: Element,
  desiredScale: number,
  inset = ONBOARDING_VIEWPORT_INSET,
): FocusTransform {
  if (desiredScale <= 1) {
    return { scale: 1, originX: "50%", originY: "50%" };
  }

  const box = el.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const { x: originXFrac, y: originYFrac } = resolveOriginFraction(box, inset);
  const originX = box.left + box.width * originXFrac;
  const originY = box.top + box.height * originYFrac;

  const maxScale = maxUniformScaleForOrigin(box, originX, originY, inset, vw, vh);
  const scale = Math.min(desiredScale, maxScale);

  return {
    scale: scale <= 1.008 ? 1 : scale,
    originX: `${originXFrac * 100}%`,
    originY: `${originYFrac * 100}%`,
  };
}

type StackBoost = { el: HTMLElement; zIndex: string };
type OpacityBoost = { el: HTMLElement; opacity: string };

/** Raise the ActionSheet portal when the spotlight target lives inside it. */
export function boostOnboardingSheetHost(el: HTMLElement): StackBoost[] {
  const root = el.closest(".starpay-overlay-root");
  if (!(root instanceof HTMLElement)) return [];
  return [{ el: root, zIndex: root.style.zIndex }];
}

export function applyOnboardingSheetHostBoost(boosted: StackBoost[]): void {
  for (const { el } of boosted) {
    el.style.zIndex = String(OVERLAY_Z.onboardingSheetHost);
  }
}

/** Raise fixed/sticky ancestors so spotlight targets aren't trapped under the overlay. */
export function boostFocusedStacking(el: HTMLElement): StackBoost[] {
  const boosted: StackBoost[] = [];
  let node: HTMLElement | null = el;

  while (node && node !== document.body) {
    const pos = window.getComputedStyle(node).position;
    if (pos === "fixed" || pos === "sticky") {
      boosted.push({ el: node, zIndex: node.style.zIndex });
      node.style.zIndex = String(ONBOARDING_FOCUS_Z);
    }
    node = node.parentElement;
  }

  return boosted;
}

export function restoreFocusedStacking(boosted: StackBoost[]) {
  for (const { el, zIndex } of boosted) {
    el.style.zIndex = zIndex;
  }
}

/** Undo multiplicative opacity from dimmed ancestors during focus. */
export function boostFocusedOpacityChain(el: HTMLElement): OpacityBoost[] {
  const boosted: OpacityBoost[] = [];
  let node: HTMLElement | null = el;

  while (node && node !== document.body) {
    const computed = Number(window.getComputedStyle(node).opacity);
    if (computed < 0.999) {
      boosted.push({ el: node, opacity: node.style.opacity });
      node.style.opacity = "1";
    }
    node = node.parentElement;
  }

  return boosted;
}

export function restoreFocusedOpacityChain(boosted: OpacityBoost[]) {
  for (const { el, opacity } of boosted) {
    el.style.opacity = opacity;
  }
}
