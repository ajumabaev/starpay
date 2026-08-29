export type OnboardingStepDef = {
  /** Globally unique id, stored in backend when seen. */
  id: string;
  /** CSS selector — prefer `[data-onboard="…"]`. */
  target: string;
  titleKey: string;
  bodyKey: string;
  /** Extra air around the cutout (px). */
  padding?: number;
  /** Cutout corner radius (px). Falls back to measured target radius. */
  radius?: number;
  /** Scale applied to the focused element while active. */
  focusScale?: number;
  /** Tooltip placement relative to target. */
  placement?: "top" | "bottom" | "auto";
  /** Auto-skip when target never appears (empty lists, etc.). */
  optional?: boolean;
  /** Max ms to wait for target before optional skip or missing fallback. */
  waitTimeoutMs?: number;
  /** Wait until target is visible and not disabled (CTA buttons). */
  requireInteractive?: boolean;
};

export type OnboardingFlowDef = {
  /** Flow id — page path (`/`) or prompt id (`channel-subscribe`). */
  id: string;
  stepIds: string[];
  /** Mark this page id complete when flow finishes or is skipped. */
  pageMark?: string;
};

export type OnboardingRect = {
  top: number;
  left: number;
  width: number;
  height: number;
  radius: number;
};

/** Default scale while an element is spotlighted. Kept subtle — clamped per target. */
export const ONBOARDING_DEFAULT_FOCUS_SCALE = 1.04;
