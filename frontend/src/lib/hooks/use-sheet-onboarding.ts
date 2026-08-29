"use client";

import { useEffect, useRef } from "react";

import { cancelOnboardingFlow, requestOnboardingFlow } from "@/lib/onboarding/deferred";

/** Wait for sheet animation before spotlight (matches channel subscribe timing). */
const SHEET_ONBOARDING_DELAY_MS = 720;

/**
 * Start a deferred onboarding flow after an ActionSheet opens and content is ready.
 * Re-armed each time the sheet closes and opens again until steps are marked seen server-side.
 */
export function useSheetOnboarding(flowId: string, open: boolean, ready = true) {
  const armedRef = useRef(false);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (!open) {
      if (wasOpenRef.current) cancelOnboardingFlow(flowId);
      wasOpenRef.current = false;
      armedRef.current = false;
      return;
    }
    wasOpenRef.current = true;
    if (!ready || armedRef.current) return;

    const timer = window.setTimeout(() => {
      armedRef.current = true;
      requestOnboardingFlow(flowId);
    }, SHEET_ONBOARDING_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [flowId, open, ready]);
}
