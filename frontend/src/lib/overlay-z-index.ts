/** Canonical overlay stacking — onboarding must sit above sheets/modals. */
export const OVERLAY_Z = {
  splash: 60,
  bottomNav: 40,
  sheet: 110,
  /** Dim layer + cutout (below boosted sheet host when touring inside a sheet). */
  onboardingScrim: 135,
  /** Entire ActionSheet portal while it hosts the spotlight target. */
  onboardingSheetHost: 137,
  onboardingFocusRing: 138,
  onboardingTooltip: 139,
  onboardingWelcome: 140,
  toast: 200,
} as const;
