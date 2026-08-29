import type { OnboardingRect, OnboardingStepDef } from "@/lib/onboarding/types";

const VIEWPORT_MARGIN = 16;
const GAP = 12;
const TOOLTIP_MAX_WIDTH = 320;

export { VIEWPORT_MARGIN };

export type TooltipLayout = {
  top: number;
  left: number;
  width: number;
};

/** Keep tooltip fully inside the viewport; flip above/below when needed. */
export function fitTooltipInViewport(
  target: OnboardingRect,
  tipWidth: number,
  tipHeight: number,
  placement: OnboardingStepDef["placement"] = "auto",
): TooltipLayout {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const width = Math.min(Math.max(tipWidth, 200), TOOLTIP_MAX_WIDTH, vw - VIEWPORT_MARGIN * 2);

  const spaceAbove = target.top - VIEWPORT_MARGIN;
  const spaceBelow = vh - (target.top + target.height) - VIEWPORT_MARGIN;

  let above =
    placement === "top" ||
    (placement === "auto" && target.top + target.height > vh * 0.58);

  if (above && spaceAbove < tipHeight + GAP && spaceBelow > spaceAbove) above = false;
  if (!above && spaceBelow < tipHeight + GAP && spaceAbove > spaceBelow) above = true;

  let top = above
    ? target.top - GAP - tipHeight
    : target.top + target.height + GAP;

  top = Math.max(VIEWPORT_MARGIN, Math.min(vh - VIEWPORT_MARGIN - tipHeight, top));

  // Wide targets (nav bar, full-width rows) — span usable width.
  if (target.width >= vw * 0.62) {
    return {
      top,
      left: VIEWPORT_MARGIN,
      width: vw - VIEWPORT_MARGIN * 2,
    };
  }

  const targetCenter = target.left + target.width / 2;
  let left = targetCenter - width / 2;

  if (left < VIEWPORT_MARGIN) {
    left = VIEWPORT_MARGIN;
  } else if (left + width > vw - VIEWPORT_MARGIN) {
    left = vw - VIEWPORT_MARGIN - width;
  }

  // Narrow target hugging an edge — align card to target side when clamped.
  if (target.left < vw * 0.2 && left === VIEWPORT_MARGIN) {
    left = Math.max(VIEWPORT_MARGIN, Math.min(target.left, vw - VIEWPORT_MARGIN - width));
  } else if (target.left + target.width > vw * 0.8 && left + width >= vw - VIEWPORT_MARGIN) {
    left = Math.min(vw - VIEWPORT_MARGIN - width, target.left + target.width - width);
    left = Math.max(VIEWPORT_MARGIN, left);
  }

  return { top, left, width };
}

const ESTIMATED_TOOLTIP_HEIGHT = 148;

/** Fallback placement before the tooltip DOM is measured. */
export function estimateTooltipLayout(
  target: OnboardingRect,
  placement: OnboardingStepDef["placement"] = "auto",
): TooltipLayout {
  const vw = window.innerWidth;
  const width = Math.min(TOOLTIP_MAX_WIDTH, vw - VIEWPORT_MARGIN * 2);
  return fitTooltipInViewport(target, width, ESTIMATED_TOOLTIP_HEIGHT, placement);
}
