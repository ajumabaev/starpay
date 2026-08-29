const ONBOARDING_OVERLAY_IDS = new Set(["onboarding-spotlight", "onboarding-welcome"]);

/** Onboarding overlays highlight UI inside sheets — they must not close them. */
export function isOnboardingOverlayId(id: string | null): boolean {
  return id != null && ONBOARDING_OVERLAY_IDS.has(id);
}
