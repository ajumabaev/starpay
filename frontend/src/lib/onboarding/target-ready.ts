const MIN_OPACITY = 0.92;

/** Element is painted and has non-zero box (ignores disabled dimming). */
export function isTargetPresent(el: Element): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden") return false;
  const box = el.getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}

/** Element is visibly opaque — use with requireInteractive, not default wait. */
export function isTargetVisible(el: Element): boolean {
  if (!isTargetPresent(el)) return false;
  const style = window.getComputedStyle(el);
  return Number(style.opacity) >= MIN_OPACITY;
}

/** Buttons/inputs that onboarding should wait for (not dimmed/disabled). */
export function isTargetInteractive(el: Element): boolean {
  if (!(el instanceof HTMLElement)) return false;
  if (!isTargetVisible(el)) return false;
  if (el.inert) return false;
  if (el.getAttribute("aria-disabled") === "true") return false;
  if ("disabled" in el && (el as HTMLButtonElement).disabled) return false;
  return true;
}

export function isOnboardingTargetReady(
  el: Element,
  opts?: { requireInteractive?: boolean },
): boolean {
  if (!isTargetPresent(el)) return false;
  if (opts?.requireInteractive && !isTargetInteractive(el)) return false;
  return true;
}
